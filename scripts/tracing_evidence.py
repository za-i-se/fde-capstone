"""Make real traces, read them back from the trace viewer, and measure what tracing costs.

Run with the local stack and the trace viewer up (`make up` or the single services, `make traces`).
Four parts, each written into the report:

    pipeline   the small dataset goes through ingestion, the real event stream (a topic of its
               own) and the worker, into a throwaway database. A share of the transactions is
               traced from ingestion on; every alert is traced
    api        on the development database, as demo users through the API: one question to the
               copilot with the configured model, then a payout hold proposed, approved and
               executed (and released again the same way)
    read back  the traces are fetched from the viewer's API and checked: the spans that belong
               together are in one trace, and nothing the viewer holds contains a planted value,
               the shape of a card number or of contact data, or an attribute outside the list
    cost       the time the worker spends per transaction with tracing off, at the configured
               share and with every transaction traced

    uv run python scripts/tracing_evidence.py

本物のトレースを作り、トレースの画面から読み戻し、トレースにかかる費用を測る。

ローカルの環境とトレースの画面を起動してから実行する。4つの部分からなり、どれもレポートに書く:

    pipeline   小さいデータセットを、取り込み → 本物のイベントストリーム（専用のトピック）→ ワーカーと通し、
               使い捨てのデータベースに入れる。取引の一部を取り込みから追い、アラートはすべて追う
    api        開発用のデータベースで、見本の利用者として API を通す: 設定されたモデルでコパイロットに1問、
               そのあと、支払いの保留を提案・承認・実行する（同じ手順で、解除もする）
    read back  トレースを画面の API から取り出して確かめる: 一緒であるべきスパンが1本のトレースにあること、
               そして、画面が持っているものに、仕込んだ値、カード番号や連絡先の形、一覧にない属性がないこと
    cost       ワーカーが取引1件にかける時間を、トレースなし・設定した割合・全件、で測る
"""

import argparse
import copy
import json
import re
import secrets
import statistics
import tempfile
import time
import urllib.request
from pathlib import Path

import psycopg
from fastapi.testclient import TestClient
from psycopg import sql
from psycopg.conninfo import make_conninfo

from datagen.build import generate, write
from datagen.config import GenConfig
from datagen.paysim import synthetic_base
from riskcopilot import tracing, worker
from riskcopilot.api.main import create_app
from riskcopilot.api.routes import CONSOLE_HEADER
from riskcopilot.api.services import Services
from riskcopilot.config import get_settings
from riskcopilot.db.connection import owner_conninfo
from riskcopilot.db.migrate import migrate
from riskcopilot.ingestion import runner
from riskcopilot.models import TransactionEvent
from riskcopilot.protection import Tokenizer
from riskcopilot.protection.text import remaining_shapes
from riskcopilot.scoring.features import FeatureState
from riskcopilot.scoring.history import load_declines, rebuild_state
from riskcopilot.scoring.model import LinearModel
from riskcopilot.scoring.scorer import Scorer
from riskcopilot.stream.kafka import KafkaConsumer, KafkaProducer, ensure_topics
from riskcopilot.stream.memory import InMemoryBroker

NEEDED = {"merchants", "device_gateway_logs", "transactions_csv", "transactions_stream"}
TOKEN_KEY = b"evidence-token-key-0123456789abcdef-012345"
VAULT_KEY = bytes(range(32))
HEADERS = {"X-Requested-With": CONSOLE_HEADER}
QUESTION = (
    "Why did merchant M-20431's refund rate triple this week, and is it fraud, an operational issue or abuse?"
)
MERCHANT = "M-20431"


def viewer(base: str, path: str) -> dict:
    """Read from the trace viewer's API. / トレースの画面の API から読む。"""
    with urllib.request.urlopen(f"{base}{path}", timeout=30) as answer:  # noqa: S310 - a local address
        return json.load(answer)


def spans_of(base: str, trace_id: str | None = None) -> list[dict]:
    """The spans the viewer holds, of one trace or of all. / 画面が持っているスパン。トレース1本か、全部。"""
    found, cursor = [], None
    while True:
        query = (
            "limit=1000"
            + (f"&trace_id={trace_id}" if trace_id else "")
            + (f"&cursor={cursor}" if cursor else "")
        )
        page = viewer(base, f"/v1/projects/riskcopilot/spans?{query}")
        found += page["data"]
        cursor = page.get("next_cursor")
        if not cursor:
            return found


def pipeline(settings, folder: Path, database: dict) -> dict:
    """Ingest the small dataset through the real stream into the throwaway database, with tracing on.

    Out: the counts, and the ID of one transaction that was traced from ingestion on.

    小さいデータセットを、本物のストリームを通して使い捨てのデータベースに取り込む。トレースは有効。
    出力: 件数と、取り込みから追った取引1件の ID。
    """
    topic = f"transactions.trace-evidence-{secrets.token_hex(3)}"
    ensure_topics(settings.kafka_bootstrap, [topic])
    runner.TRANSACTIONS_TOPIC = topic
    tracing.configure(settings, "pipeline")
    tokenizer = Tokenizer(TOKEN_KEY)
    producer = KafkaProducer(settings.kafka_bootstrap)
    started = time.monotonic()
    with psycopg.connect(database["owner"]) as owner:
        for source in runner.SOURCES:
            if source.name in NEEDED:
                runner.ingest_source(owner, source, folder, tokenizer, VAULT_KEY, None, producer)
    consumer = KafkaConsumer(settings.kafka_bootstrap, topic, f"evidence-{secrets.token_hex(3)}")
    try:
        with psycopg.connect(database["app"]) as app:
            state, _ = rebuild_state(app)
            app.rollback()
            report = worker.run(
                consumer, producer, app, until_idle=5, scorer=Scorer(LinearModel.load(), state)
            )
            picked = app.execute("SELECT txn_id FROM transactions ORDER BY txn_id").fetchall()
    finally:
        consumer.close()
        tracing.shutdown()
    sampled_ids = [row[0] for row in picked]
    tracing.configure(settings, "pipeline")
    sampled_ids = [txn_id for txn_id in sampled_ids if tracing.sampled(txn_id)]
    tracing.shutdown()
    return {
        "topic": topic,
        "share_traced_from_ingestion": settings.trace_sample_ratio,
        "transactions": report.stored,
        "alerts": report.alerts,
        "traced_from_ingestion": len(sampled_ids),
        "seconds": round(time.monotonic() - started, 1),
        "one_traced_transaction": sampled_ids[0],
    }


def api(settings) -> dict:
    """Ask the copilot one question and take a payout hold through its steps, as demo users.

    Out: the trace IDs the answers carried, and the action's ID. The hold is released again
    through the same steps, so the development database is left without a hold in place.

    見本の利用者として、コパイロットに1問尋ね、支払いの保留を手順どおりに進める。
    出力: 答えに付いてきたトレースの ID と、操作の ID。保留は、同じ手順で解除する。開発用のデータベースに、
    保留を残さない。
    """
    tracing.configure(settings, "api")
    services = Services.from_settings(settings)
    password = settings.demo_user_password.get_secret_value()

    def browser(user_id: str) -> TestClient:
        """A browser logged in as a demo user. / 見本の利用者としてログインしたブラウザ。"""
        client = TestClient(create_app(services), headers=HEADERS)
        answer = client.post("/api/login", json={"user_id": user_id, "password": password})
        if answer.status_code != 200:
            raise RuntimeError(f"login as {user_id} failed with status {answer.status_code}")
        return client

    analyst, approver = browser("u-analyst-1"), browser("u-approver1-1")
    chat = analyst.post("/api/chat", json={"message": QUESTION})
    case_id = analyst.get("/api/cases?limit=1").json()[0]["case_id"]
    proposal = {
        "action_type": "payout_hold",
        "target": MERCHANT,
        "reason": "Tracing evidence: hold and release",
        "case_id": case_id,
    }
    proposed = analyst.post("/api/actions", json=proposal)
    action_id = proposed.json()["action_id"]
    approved = approver.post(f"/api/actions/{action_id}/approve", json={})
    executed = analyst.post(f"/api/actions/{action_id}/run")
    reversal = analyst.post(f"/api/actions/{action_id}/reverse", json={"reason": "Tracing evidence: release"})
    reversal_id = reversal.json()["action_id"]
    approver.post(f"/api/actions/{reversal_id}/approve", json={})
    released = analyst.post(f"/api/actions/{reversal_id}/run")
    services.close()
    tracing.shutdown()
    return {
        "question": QUESTION,
        "chat_status": chat.json()["status"],
        "chat_trace": chat.headers["X-Trace-Id"],
        "action_id": action_id,
        "case_id": case_id,
        "action_traces": [answer.headers["X-Trace-Id"] for answer in (proposed, approved, executed)],
        "hold_after_the_run": released.json()["status"],
    }


def read_back(base: str, made: dict, canaries: list[str]) -> dict:
    """Fetch the traces from the viewer and check what belongs together and what must not be there.

    画面からトレースを取り出し、一緒であるべきものと、あってはならないものを確かめる。
    """
    everything = spans_of(base)
    # What a span says: its name, its attributes, its status text and its events. The viewer's own
    # IDs and times are left out; an ID of sixteen digits is not a card number.
    # スパンが語るもの: 名前、属性、状態の文、イベント。画面自身の ID と時刻は除く
    # （16 桁の数字の ID は、カード番号ではない）。
    said = [[s["name"], s["attributes"], s.get("status_message"), s.get("events")] for s in everything]
    text = json.dumps(said)
    transaction = [
        span
        for span in everything
        if span["attributes"].get("txn.id") == made["pipeline"]["one_traced_transaction"]
    ]
    transaction_traces = {span["context"]["trace_id"] for span in transaction}
    in_trace = [s for s in everything if s["context"]["trace_id"] in transaction_traces]
    chat = spans_of(base, made["api"]["chat_trace"])
    steps = [s for s in everything if s["attributes"].get("action.id") == made["api"]["action_id"]]
    names = sorted({name for span in everything for name in span["attributes"]})
    alerts = [
        s for s in everything if s["name"] == "worker.transaction" and s["attributes"].get("alert.raised")
    ]
    proposals = [s for s in steps if s["name"] == "action.propose"]
    allowed = tracing.ALLOWED
    return {
        "spans_in_the_viewer": len(everything),
        "transaction_trace": {
            "traces": len(transaction_traces),
            "spans": sorted(span["name"] for span in in_trace),
        },
        "chat_trace": {
            "spans": sorted(span["name"] for span in chat),
            "model_calls": sum(1 for span in chat if span["name"] == "llm.call"),
            "tools": sorted(
                s["attributes"].get("tool.name", "") for s in chat if s["name"] == "copilot.tool"
            ),
            "tokens_in": sum(s["attributes"].get("llm.token_count.prompt", 0) for s in chat),
            "tokens_out": sum(s["attributes"].get("llm.token_count.completion", 0) for s in chat),
        },
        "alert_traces": {
            "traces": len(alerts),
            "naming_their_case": sum(1 for span in alerts if "case.id" in span["attributes"]),
        },
        "proposal_names_its_case": any(
            s["attributes"].get("case.id") == made["api"]["case_id"] for s in proposals
        ),
        "action_steps": [
            f"{s['attributes']['action.step']}: {s['attributes'].get('action.status')}"
            for s in sorted(steps, key=lambda span: span["start_time"])
        ],
        "leak_check": {
            "planted_values_found": sum(1 for value in canaries if value in text),
            "card_number_shapes": len(re.findall(r"(?<![\w.])\d{13,19}(?![\w.])", text)),
            "other_sensitive_shapes": sorted(set(remaining_shapes(text))),
            "attribute_names_outside_the_list": [name for name in names if name not in allowed],
            "question_text_found": QUESTION[:40] in text,
            "events_on_spans": sum(len(span.get("events") or []) for span in everything),
        },
    }


def cost(settings, folder: Path, database: dict) -> dict:
    """The worker's time per transaction (parse, score, and the tracing decision), three ways.

    The same messages are handled with tracing off, with the configured share traced from
    ingestion on, and with every transaction traced. Storing is left out: it is the same in all
    three and several times larger. Each way is run three times; the middle one is reported.

    ワーカーが取引1件にかける時間（読み取り、採点、トレースの判断）を、3通りで測る。
    同じメッセージを、トレースなし・設定した割合・全件、で処理する。保存は含めない（3通りとも同じで、
    何倍も大きいため）。それぞれ3回動かし、真ん中の値を報告する。
    """
    broker = InMemoryBroker()
    tokenizer = Tokenizer(TOKEN_KEY)
    with psycopg.connect(database["owner"]) as owner:
        for source in runner.SOURCES:
            if source.name in NEEDED:
                runner.ingest_source(owner, source, folder, tokenizer, VAULT_KEY, None, broker.producer())
    messages = broker.topics[runner.TRANSACTIONS_TOPIC]
    with psycopg.connect(database["app"]) as app:
        declines = load_declines(app)
    traced_count = {}

    def one_run(mode: str) -> list[float]:
        """Handle every message once, from the same empty history; out: nanoseconds per message.

        全メッセージを1回処理する。毎回、同じ空の履歴から始める。出力: メッセージごとのナノ秒。
        """
        if mode != "off":
            share = 1.0 if mode == "all" else settings.trace_sample_ratio
            apart = {"trace_sample_ratio": share, "trace_project": "riskcopilot-cost-measurement"}
            tracing.configure(settings.model_copy(update=apart), "cost")
        scorer = Scorer(LinearModel.load(), FeatureState(copy.deepcopy(declines)))
        taken, traced_here = [], 0
        for message in messages:
            started = time.perf_counter_ns()
            received_at = time.time_ns()
            event = TransactionEvent.model_validate_json(message.value)
            score = scorer.score(event)
            scored_at = time.time_ns()
            carried = (
                {"traceparent": "00-" + "1" * 32 + "-" + "2" * 16 + "-01"}
                if tracing.sampled(event.txn_id)
                else {}
            )
            traced = type(message)(message.topic, message.key, message.value, 0, 0, tuple(carried.items()))
            worker._trace(traced, event, score, "inserted", received_at, scored_at)
            taken.append(time.perf_counter_ns() - started)
            traced_here += bool(carried) or score.band != "none"
        tracing.shutdown()
        traced_count[mode] = traced_here if mode != "off" else 0
        return taken

    result = {}
    for mode in ("off", "share", "all"):
        runs = sorted((one_run(mode) for _ in range(3)), key=statistics.mean)
        middle = sorted(runs[1])
        result[mode] = {
            "transactions_traced": traced_count[mode],
            "mean_microseconds": round(statistics.mean(middle) / 1000, 1),
            "median_microseconds": round(statistics.median(middle) / 1000, 1),
            "p99_microseconds": round(middle[int(len(middle) * 0.99)] / 1000, 1),
        }
    result["transactions"] = len(messages)
    return result


def main() -> int:
    """Run the four parts and write the report. / 4つの部分を実行し、レポートを書く。"""
    parser = argparse.ArgumentParser(description="Make traces, read them back, measure the cost.")
    parser.add_argument("--viewer", default="http://127.0.0.1:6006")
    parser.add_argument("--report-out", type=Path, default=Path("docs/evidence/tracing.json"))
    parser.add_argument("--cost-only", action="store_true", help="measure the cost again, keep the rest")
    args = parser.parse_args()
    settings = get_settings().model_copy(update={"trace_endpoint": f"{args.viewer}/v1/traces"})

    admin = psycopg.connect(owner_conninfo(settings), autocommit=True)
    suffix = secrets.token_hex(4)
    name, role, password = f"rc_trace_{suffix}", f"rc_trace_app_{suffix}", secrets.token_urlsafe(16)
    admin.execute(sql.SQL("CREATE DATABASE {}").format(sql.Identifier(name)))
    owner = make_conninfo(owner_conninfo(settings), dbname=name)
    migrate(owner, role, password)
    database = {"owner": owner, "app": make_conninfo(owner, user=role, password=password)}
    try:
        with tempfile.TemporaryDirectory() as scratch:
            folder = Path(scratch)
            cfg = GenConfig.small()
            write(
                generate(cfg, synthetic_base(cfg.n_transactions * 2, cfg.seed)), cfg, folder, "synthetic-base"
            )
            canaries = [entry["value"] for entry in json.loads((folder / "canaries.json").read_text())]
            if args.cost_only:
                kept = json.loads(args.report_out.read_text(encoding="utf-8"))
                made = {part: kept[part] for part in ("pipeline", "api", "read_back")}
            else:
                made = {"pipeline": pipeline(settings, folder, database)}
                print("pipeline", json.dumps(made["pipeline"]), flush=True)
                made["api"] = api(settings)
                print("api", json.dumps(made["api"]), flush=True)
                time.sleep(3)
                made["read_back"] = read_back(args.viewer, made, canaries)
                print("read back", json.dumps(made["read_back"]), flush=True)
            made["cost_per_transaction"] = cost(settings, folder, database)
            print("cost", json.dumps(made["cost_per_transaction"]), flush=True)
    finally:
        admin.execute(sql.SQL("DROP DATABASE {} WITH (FORCE)").format(sql.Identifier(name)))
        admin.execute(sql.SQL("DROP ROLE {}").format(sql.Identifier(role)))
        admin.close()
    report = {"viewer": "Arize Phoenix version-23.0.0", "model": settings.llm_model, **made}
    args.report_out.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print(f"\nreport: {args.report_out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
