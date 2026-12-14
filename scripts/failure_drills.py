"""Inject three failures into the running local stack and write down what happened.

Run with the local stack up (`make up`, or PostgreSQL, Redpanda and Qdrant on their own). Every
drill makes the real failure, not a stand-in for it:

    stream     the small dataset waits on the real event stream while the worker is stopped, and
               the worker's catching up is measured. Then the broker's process is killed while
               the worker is in the middle of the transactions, and started again. Then the
               broker is stopped while ingestion publishes, and the file is published again
    llm        the connection to the model provider is cut between the application and the
               provider: first it hangs (timeouts), then it is refused. Meanwhile the worker
               scores, and people ask the copilot and draft a letter. Then the provider is back
    vectors    the vector database's container is stopped while a question is searched, started
               again, and the index is repaired

The stream and scoring parts use throwaway databases and topics of their own. The copilot and
search parts use the development database, as demo users, and leave a few conversations, one
degraded and one new draft of a dispute that is not one of the two showcase disputes.

    uv run python -m scripts.failure_drills            # all three
    uv run python -m scripts.failure_drills --only stream

動いているローカルの環境に、3つの障害を起こし、何が起きたかを書き残す。

どの訓練も、代役ではなく、本物の障害を起こす:

    stream     ワーカーを止めたまま、小さいデータセットを本物のイベントストリームに待たせ、ワーカーが
               追いつくまでを測る。次に、ワーカーが取引を処理している最中に、ブローカーのプロセスを
               強制終了し、起動し直す。次に、取り込みが送っている最中にブローカーを止め、ファイルを送り直す
    llm        アプリとモデルのプロバイダーのあいだの接続を切る: まず、返事が来ない状態（タイムアウト）。
               次に、接続を断られる状態。そのあいだ、ワーカーは採点し、人はコパイロットに尋ね、下書きを作る。
               そのあと、プロバイダーが戻る
    vectors    質問を検索している最中に、ベクトル DB のコンテナを止め、起動し直し、索引を直す

ストリームと採点の部分は、専用の使い捨てのデータベースとトピックを使う。コパイロットと検索の部分は、
開発用のデータベースを、見本の利用者として使う。会話が数件と、2つの見本の異議ではない異議の下書きが
2つ（劣化モードのものと、新しいもの）残る。
"""

import argparse
import contextlib
import gc
import json
import os
import secrets
import select
import socket
import socketserver
import statistics
import subprocess
import sys
import tempfile
import threading
import time
from collections import Counter
from collections.abc import Iterator
from pathlib import Path

import psycopg
from fastapi.testclient import TestClient
from psycopg import sql
from psycopg.conninfo import make_conninfo

from datagen.build import generate, write
from datagen.config import GenConfig
from datagen.paysim import synthetic_base
from riskcopilot import worker
from riskcopilot.api.main import create_app
from riskcopilot.api.routes import CONSOLE_HEADER
from riskcopilot.api.services import Services
from riskcopilot.config import Settings, get_settings
from riskcopilot.db.connection import app_conninfo, owner_conninfo
from riskcopilot.db.migrate import migrate
from riskcopilot.ingestion import runner
from riskcopilot.ingestion.runner import IngestionAborted
from riskcopilot.llm.gateway import build_gateway
from riskcopilot.protection import Tokenizer
from riskcopilot.retrieval import indexer
from riskcopilot.scoring.history import rebuild_state
from riskcopilot.scoring.model import LinearModel
from riskcopilot.scoring.scorer import Scorer
from riskcopilot.stream.kafka import KafkaConsumer, KafkaProducer, ensure_topics

NEEDED = {"merchants", "device_gateway_logs", "transactions_csv", "transactions_stream"}
TOKEN_KEY = b"drill-token-key-0123456789abcdef-0123456789"
VAULT_KEY = bytes(range(32))
HEADERS = {"X-Requested-With": CONSOLE_HEADER}
QUESTION = (
    "Why did merchant M-20431's refund rate triple this week, and is it fraud, an operational issue or abuse?"
)
SEARCH_QUESTION = "What evidence is needed to contest a dispute about goods that were not received?"
SHOWCASE = {"CB-77812", "CB-13783"}
COUNTS = {
    "transactions": "SELECT count(*) FROM transactions",
    "scores": "SELECT count(*) FROM scores",
    "alerts": "SELECT count(*) FROM alerts",
    "alerts_distinct_transactions": "SELECT count(DISTINCT txn_id) FROM alerts",
    "cases": "SELECT count(*) FROM cases",
    "most_open_cases_of_one_customer": (
        "SELECT coalesce(max(n), 0) FROM (SELECT count(*) AS n FROM cases WHERE status = 'open' "
        "GROUP BY customer_ref) AS per_customer"
    ),
}


def docker(*arguments: str) -> str:
    """Run one docker command and return what it printed. / docker のコマンドを1つ実行し、出力を返す。"""
    done = subprocess.run(["docker", *arguments], capture_output=True, text=True, check=True, timeout=180)  # noqa: S603, S607
    return done.stdout.strip()


def container(service: str) -> str:
    """The ID of the running container of a compose service.

    compose のサービスの、動いているコンテナの ID。
    """
    return docker("compose", "ps", "-aq", service)


@contextlib.contextmanager
def scratch_database(settings: Settings) -> Iterator[dict]:
    """A migrated throwaway database with a role of its own; dropped at the end.

    Out: the connection strings of the owner and of the application role.

    migration を済ませた使い捨てのデータベースと、専用の役割。終わったら消す。
    出力: 持ち主の役割と、アプリ用の役割の、接続の文字列。
    """
    admin = psycopg.connect(owner_conninfo(settings), autocommit=True)
    suffix = secrets.token_hex(4)
    name, role, password = f"rc_drill_{suffix}", f"rc_drill_app_{suffix}", secrets.token_urlsafe(16)
    admin.execute(sql.SQL("CREATE DATABASE {}").format(sql.Identifier(name)))
    owner = make_conninfo(owner_conninfo(settings), dbname=name)
    try:
        migrate(owner, role, password)
        yield {"owner": owner, "app": make_conninfo(owner, user=role, password=password)}
    finally:
        admin.execute(sql.SQL("DROP DATABASE {} WITH (FORCE)").format(sql.Identifier(name)))
        admin.execute(sql.SQL("DROP ROLE IF EXISTS {}").format(sql.Identifier(role)))
        admin.close()


def new_topic(settings: Settings) -> str:
    """A topic of this drill's own on the real broker. / 本物のブローカーの上の、この訓練専用のトピック。"""
    topic = f"transactions.drill-{secrets.token_hex(3)}"
    ensure_topics(settings.kafka_bootstrap, [topic])
    return topic


def publish(settings: Settings, folder: Path, database: dict, topic: str, only_stream: bool = False) -> int:
    """Ingest the small dataset; its stream source is published to `topic`. Out: events published.

    Raises `IngestionAborted` when the broker did not take the events.

    小さいデータセットを取り込む。ストリームのソースは、`topic` に送る。出力: 送ったイベントの数。
    ブローカーがイベントを受け取らなかったときは、`IngestionAborted` を出す。
    """
    runner.TRANSACTIONS_TOPIC = topic
    tokenizer = Tokenizer(TOKEN_KEY)
    producer = KafkaProducer(settings.kafka_bootstrap)
    published = 0
    with psycopg.connect(database["owner"]) as owner:
        for source in runner.SOURCES:
            to_stream = source.name in NEEDED and source.sink == "stream"
            if to_stream or (source.name in NEEDED and not only_stream):
                report = runner.ingest_source(owner, source, folder, tokenizer, VAULT_KEY, None, producer)
                published += report.inserted if to_stream else 0
    return published


def count(conninfo: str, query: str = COUNTS["transactions"]) -> int:
    """One number from the database. / データベースから、数を1つ。"""
    with psycopg.connect(conninfo) as connection:
        return connection.execute(query).fetchone()[0]


def counts(conninfo: str) -> dict[str, int]:
    """What the worker left in a database. / ワーカーがデータベースに残したもの。"""
    with psycopg.connect(conninfo) as connection:
        return {name: connection.execute(query).fetchone()[0] for name, query in COUNTS.items()}


class Sampler(threading.Thread):
    """Reads the number of stored transactions four times a second, with the time of each reading.

    保存されている取引の数を、1秒に4回、時刻つきで読む。
    """

    def __init__(self, conninfo: str) -> None:
        """Remember the database; nothing is read yet. / データベースを覚える。まだ何も読まない。"""
        super().__init__(daemon=True)
        self.conninfo = conninfo
        self.samples: list[tuple[float, int]] = []
        self._stop_asked = threading.Event()

    def run(self) -> None:
        """Read until stopped. / 止められるまで読む。"""
        with psycopg.connect(self.conninfo, autocommit=True) as connection:
            while not self._stop_asked.is_set():
                stored = connection.execute(COUNTS["transactions"]).fetchone()[0]
                self.samples.append((time.monotonic(), stored))
                self._stop_asked.wait(0.25)

    def stop(self) -> list[tuple[float, int]]:
        """Stop reading and return the readings. / 読むのをやめ、読んだものを返す。"""
        self._stop_asked.set()
        self.join(5)
        return self.samples


def one_life(settings: Settings, database: dict, topic: str, group: str, until_idle: float = 3.0):
    """One life of the scoring worker, started the way its own entry point starts it.

    The history is rebuilt from the database and the group's committed position is taken up.
    Out: the worker's counts. An error of the broker or the database ends the life and is raised.

    採点ワーカーの1回の生涯。ワーカー自身の入口と同じ手順で始める。
    履歴はデータベースから作り直し、グループが確定した位置から読む。出力: ワーカーの件数。
    ブローカーやデータベースのエラーは、生涯を終わらせ、そのまま外に出る。
    """
    consumer = KafkaConsumer(settings.kafka_bootstrap, topic, group)
    try:
        with psycopg.connect(database["app"]) as connection:
            state, _ = rebuild_state(connection)
            connection.rollback()
            scorer = Scorer(LinearModel.load(), state)
            return worker.run(
                consumer, KafkaProducer(settings.kafka_bootstrap), connection, until_idle, scorer=scorer
            )
    finally:
        with contextlib.suppress(Exception):
            consumer.close()


def catch_up(settings: Settings, database: dict, topic: str, waiting: int) -> dict:
    """Start the worker on a backlog and measure until nothing is waiting.

    Out: the size of the backlog, the seconds from the worker's start to the first and to the
    last stored transaction, the rate while storing, and the backlog every two seconds.

    たまったメッセージに対してワーカーを起動し、待ちがなくなるまでを測る。
    出力: たまっていた数、ワーカーの起動から最初と最後の取引が保存されるまでの秒数、
    保存しているあいだの速さ、2秒ごとの残りの数。
    """
    before = count(database["app"])
    sampler = Sampler(database["app"])
    sampler.start()
    started = time.monotonic()
    report = one_life(settings, database, topic, f"drill-{secrets.token_hex(3)}")
    samples = sampler.stop()
    first = next(at for at, stored in samples if stored > before)
    last = next(at for at, stored in samples if stored >= before + waiting)
    return {
        "waiting_when_the_worker_started": waiting,
        "seconds_until_the_first_was_stored": round(first - started, 1),
        "seconds_until_nothing_was_waiting": round(last - started, 1),
        "transactions_per_second_while_catching_up": round(waiting / max(last - first, 0.25)),
        "still_waiting_every_two_seconds": [
            before + waiting - stored for at, stored in samples[::8] if at <= last + 0.5
        ],
        "stored": report.stored,
        "alerts": report.alerts,
        "duplicates": report.duplicates,
    }


def broker_answers(settings: Settings, wait: float = 120.0) -> float:
    """Wait until the broker answers again. Out: the seconds waited. / ブローカーが答えるまで待つ。"""
    started = time.monotonic()
    while time.monotonic() - started < wait:
        try:
            ensure_topics(settings.kafka_bootstrap, [])
            return time.monotonic() - started
        except Exception:  # noqa: BLE001, S110 - any error means "not yet"
            time.sleep(0.5)
    raise RuntimeError("the broker did not come back")


def until_stored(settings: Settings, database: dict, topic: str, group: str, target: int, limit: float):
    """Keep a worker alive, the way a supervisor does, until `target` transactions are stored.

    Out: how each life ended ("idle", or the kind of the error), with its counts.

    監視役がするように、ワーカーを生かし続ける。`target` 件の取引が保存されるまで。
    出力: それぞれの生涯の終わり方（"idle" か、エラーの種類）と、件数。
    """
    lives = []
    deadline = time.monotonic() + limit
    while count(database["app"]) < target and time.monotonic() < deadline:
        try:
            report = one_life(settings, database, topic, group)
            lives.append({"ended": "idle", "stored": report.stored, "duplicates": report.duplicates})
        except Exception as error:  # noqa: BLE001 - the drill records every way a life can end
            lives.append({"ended": type(error).__name__})
            time.sleep(1)
    return lives


def stream_drill(settings: Settings, folder: Path) -> dict:
    """Backlog, a killed broker, and a broker that is down while ingestion publishes.

    たまったメッセージ、強制終了されたブローカー、取り込みが送っている最中に止まっているブローカー。
    """
    result: dict = {}
    with scratch_database(settings) as database:
        topic = new_topic(settings)
        waiting = publish(settings, folder, database, topic)
        result["backlog"] = catch_up(settings, database, topic, waiting)
        reference = counts(database["app"])
    result["reference_counts"] = reference

    with scratch_database(settings) as database:
        topic, group = new_topic(settings), f"drill-{secrets.token_hex(3)}"
        waiting = publish(settings, folder, database, topic)
        before = count(database["app"])
        target = before + waiting
        broker = container("redpanda")
        crash: dict = {}

        def kill_and_restart() -> None:
            """Kill the broker when a third is stored; start it eight seconds later.

            3分の1が保存されたところで、ブローカーを強制終了する。8秒後に起動する。
            """
            while count(database["app"]) < before + waiting // 3:
                time.sleep(0.05)
            crash["stored_when_killed"] = count(database["app"]) - before
            docker("kill", "--signal", "KILL", broker)
            crash["killed_at"] = time.monotonic()
            time.sleep(8)
            docker("start", broker)
            broker_answers(settings)
            crash["answering_at"] = time.monotonic()
            crash["stored_when_answering"] = count(database["app"]) - before

        killer = threading.Thread(target=kill_and_restart, daemon=True)
        killer.start()
        lives = until_stored(settings, database, topic, group, target, limit=240)
        killer.join(150)
        done_at = time.monotonic()
        after_crash = counts(database["app"])
        result["broker_killed"] = {
            "published_before": waiting,
            "stored_when_the_broker_was_killed": crash.get("stored_when_killed"),
            "seconds_the_broker_did_not_answer": round(crash["answering_at"] - crash["killed_at"], 1),
            "stored_when_the_broker_answered_again": crash.get("stored_when_answering"),
            "seconds_from_answering_again_to_everything_stored": round(
                max(done_at - crash["answering_at"], 0), 1
            ),
            "worker_lives": lives,
            "delivered_again_and_skipped": sum(life.get("duplicates", 0) for life in lives),
            "counts": after_crash,
            "same_as_without_a_crash": after_crash == reference,
        }

        docker("stop", broker)
        started = time.monotonic()
        try:
            publish(settings, folder, database, topic, only_stream=True)
            refused = "published (unexpected)"
        except IngestionAborted as error:
            refused = str(error)
        gave_up_after = time.monotonic() - started
        gc.collect()
        with psycopg.connect(database["owner"]) as owner:
            run_status = owner.execute(
                "SELECT status FROM ingestion_runs ORDER BY started_at DESC LIMIT 1"
            ).fetchone()[0]
        docker("start", broker)
        back_after = broker_answers(settings)
        again = publish(settings, folder, database, topic, only_stream=True)
        replayed = []
        while sum(life.get("duplicates", 0) for life in replayed) < again and len(replayed) < 20:
            try:
                report = one_life(settings, database, topic, group)
                replayed.append({"ended": "idle", "stored": report.stored, "duplicates": report.duplicates})
            except Exception as error:  # noqa: BLE001 - recorded, then the next life
                replayed.append({"ended": type(error).__name__})
        after_replay = counts(database["app"])
        result["broker_down_while_publishing"] = {
            "ingestion_ended_with": refused,
            "seconds_until_ingestion_gave_up": round(gave_up_after, 1),
            "status_of_the_run": run_status,
            "seconds_until_the_broker_answered_again": round(back_after, 1),
            "published_again": again,
            "stored_from_the_second_publishing": sum(life.get("stored", 0) for life in replayed),
            "delivered_again_and_skipped": sum(life.get("duplicates", 0) for life in replayed),
            "counts": after_replay,
            "same_as_without_a_crash": after_replay == reference,
        }
    return result


class Gate:
    """The state of the connection to the provider: "up", "hang" or "refuse".

    プロバイダーへの接続の状態: "up"（通す）、"hang"（返事をしない）、"refuse"（断る）。
    """

    def __init__(self) -> None:
        """Start with the connection up. / 接続が通る状態で始める。"""
        self.mode = "up"
        self.seen: Counter[str] = Counter()
        self.changed = threading.Event()

    def set(self, mode: str) -> None:
        """Change the mode; open tunnels and waiting connections notice.

        状態を変える。開いている接続も気づく。
        """
        self.mode = mode
        changed, self.changed = self.changed, threading.Event()
        changed.set()


class Tunnel(socketserver.BaseRequestHandler):
    """One connection of the application to the provider, through this proxy.

    The proxy only passes encrypted bytes along (HTTP CONNECT): it sees the provider's host name
    and nothing of the request, the key or the answer.

    アプリからプロバイダーへの接続1本。このプロキシを通る。
    プロキシは、暗号化されたバイトを渡すだけ（HTTP CONNECT）。見えるのはプロバイダーのホスト名だけで、
    リクエストも、鍵も、答えも見えない。
    """

    def handle(self) -> None:
        """Pass the connection on, leave it without an answer, or close it, as the gate says.

        ゲートの状態に従って、接続を通すか、返事をしないままにするか、閉じる。
        """
        gate: Gate = self.server.gate
        head = b""
        while b"\r\n\r\n" not in head:
            part = self.request.recv(4096)
            if not part:
                return
            head += part
        mode = gate.mode
        gate.seen[mode] += 1
        if mode == "refuse":
            return
        if mode == "hang":
            gate.changed.wait(120)
            return
        host, _, port = head.split()[1].decode().partition(":")
        with socket.create_connection((host, int(port)), timeout=10) as upstream:
            self.request.sendall(b"HTTP/1.1 200 Connection established\r\n\r\n")
            while gate.mode == "up":
                readable, _, _ = select.select([self.request, upstream], [], [], 0.5)
                for source in readable:
                    data = source.recv(65536)
                    if not data:
                        return
                    (upstream if source is self.request else self.request).sendall(data)


class Proxy(socketserver.ThreadingTCPServer):
    """The proxy the drill puts between the application and the provider.

    アプリとプロバイダーのあいだに置くプロキシ。
    """

    allow_reuse_address = True
    daemon_threads = True


def llm_drill(settings: Settings, folder: Path) -> dict:
    """Cut the connection to the provider while the worker scores and people use the copilot.

    The connection is cut in the network, outside the application: nothing in the application is
    replaced. Out: scoring speed before, during and after; what each person got and after how
    many seconds; how often the provider was contacted; and the recovery.

    ワーカーが採点し、人がコパイロットを使っているあいだに、プロバイダーへの接続を切る。
    切るのは、アプリの外の、ネットワークの上。アプリの中のものは、何も差し替えない。
    出力: 前・最中・後の採点の速さ、それぞれの人が何秒後に何を受け取ったか、プロバイダーに
    何回つなごうとしたか、そして回復。
    """
    if settings.openai_api_key is None:
        return {"skipped": "OPENAI_API_KEY is not set"}
    gate = Gate()
    proxy = Proxy(("127.0.0.1", 0), Tunnel)
    proxy.gate = gate
    threading.Thread(target=proxy.serve_forever, daemon=True).start()
    os.environ["HTTPS_PROXY"] = f"http://127.0.0.1:{proxy.server_address[1]}"
    os.environ["NO_PROXY"] = "127.0.0.1,localhost"
    timeout, pause = 4.0, 10.0
    drill_settings = settings.model_copy(
        update={"llm_timeout_seconds": timeout, "llm_breaker_pause_seconds": pause}
    )
    services = Services(settings=drill_settings, gateway=build_gateway(drill_settings))
    password = settings.demo_user_password.get_secret_value()

    def browser(user_id: str) -> TestClient:
        """A browser logged in as a demo user. / 見本の利用者としてログインしたブラウザ。"""
        client = TestClient(create_app(services), headers=HEADERS)
        answer = client.post("/api/login", json={"user_id": user_id, "password": password})
        if answer.status_code != 200:
            raise RuntimeError(f"login as {user_id} failed with status {answer.status_code}")
        return client

    # Two askers, because a person may ask the copilot 30 questions in ten minutes and no more.
    # 質問する人は2人。1人がコパイロットに尋ねられるのは、10 分に 30 問までのため。
    analyst, disputes = browser("u-analyst-2"), browser("u-analyst-3")

    def ask(asker: TestClient | None = None) -> dict:
        """One question to the copilot: what came back, and after how long. / コパイロットへの質問1回。"""
        started = time.monotonic()
        body = (asker or analyst).post("/api/chat", json={"message": QUESTION}).json()
        reply = {"status": body["status"], "seconds": round(time.monotonic() - started, 2)}
        if body["status"] != "answered":
            reply["message"] = body["text"]
        return reply

    def score(label: str) -> dict:
        """Measure the scoring speed in a process of its own, as the worker is one in production.

        採点の速さを、別のプロセスで測る。本番でも、ワーカーは別のプロセス。
        """
        command = [sys.executable, "-m", "scripts.failure_drills", "--measure-scoring", str(folder)]
        environment = {name: value for name, value in os.environ.items() if name != "HTTPS_PROXY"}
        done = subprocess.run(  # noqa: S603 - this script, with this interpreter
            command, capture_output=True, text=True, check=True, env=environment, timeout=300
        )
        return {"when": label, "transactions_per_second": json.loads(done.stdout.strip().splitlines()[-1])}

    result: dict = {"timeout_seconds_in_this_drill": timeout, "pause_seconds_in_this_drill": pause}
    try:
        result["before"] = ask()
        if result["before"]["status"] != "answered":
            return {"skipped": f"the copilot did not answer before the drill: {result['before']}"}
        if not gate.seen["up"]:
            return {"skipped": "the model client did not use the proxy; the connection could not be cut"}
        scoring = [score("provider answering")]

        gate.set("hang")
        during: dict = {}
        scorer = threading.Thread(target=lambda: during.update(score("provider not answering")), daemon=True)
        scorer.start()
        result["provider_hangs"] = {"questions": [ask() for _ in range(6)]}
        listed = disputes.get("/api/disputes?limit=100").json()
        candidates = [d["dispute_id"] for d in listed if d["evidence_complete"]]
        drafted = None
        for dispute_id in [d for d in candidates if d not in SHOWCASE][:8]:
            started = time.monotonic()
            draft = disputes.post(f"/api/disputes/{dispute_id}/draft").json()
            if draft.get("status") == "degraded":
                drafted = dispute_id
                result["provider_hangs"]["draft"] = {
                    "status": "degraded", "seconds": round(time.monotonic() - started, 2)
                }  # fmt: skip
                break
        scorer.join(180)
        scoring.append(during)
        result["provider_hangs"]["connections_the_provider_side_saw"] = gate.seen["hang"]

        gate.set("up")
        back_at = time.monotonic()
        time.sleep(pause + 0.5)
        result["recovery_after_hanging"] = {**ask(), "seconds_since_the_provider_was_back": pause + 0.5}
        result["recovery_after_hanging"]["seconds_since_the_provider_was_back"] = round(
            time.monotonic() - back_at, 1
        )
        if drafted:
            # A letter takes the model longer than this drill's short timeout, so the letter is
            # drafted again through a gateway with the normal timeout.
            # 手紙の下書きは、この訓練の短いタイムアウトより長くかかる。そこで、下書きのやり直しは、
            # ふつうのタイムアウトの窓口を通して行う。
            normal = Services(settings=settings, gateway=build_gateway(settings))
            usual = TestClient(create_app(normal), headers=HEADERS)
            usual.post("/api/login", json={"user_id": "u-analyst-3", "password": password})
            started = time.monotonic()
            again = usual.post(f"/api/disputes/{drafted}/draft").json()
            result["recovery_after_hanging"]["draft_of_the_same_dispute"] = {
                "dispute_id": drafted,
                "status": again.get("status"),
                "seconds": round(time.monotonic() - started, 1),
                "timeout_seconds": settings.llm_timeout_seconds,
            }
            normal.close()

        gate.set("refuse")
        result["provider_refuses"] = {
            "questions": [ask(disputes) for _ in range(5)],
            "connections_the_provider_side_saw": gate.seen["refuse"],
        }
        gate.set("up")
        time.sleep(pause + 0.5)
        result["recovery_after_refusing"] = ask(disputes)
        scoring.append(score("provider answering again"))
        result["scoring"] = scoring
        rates = [statistics.mean(entry["transactions_per_second"]) for entry in scoring]
        result["scoring_during_the_outage_against_the_mean_of_before_and_after"] = round(
            rates[1] / statistics.mean([rates[0], rates[2]]), 2
        )
    finally:
        services.close()
        proxy.shutdown()
        os.environ.pop("HTTPS_PROXY", None)
    return result


def vector_drill(settings: Settings) -> dict:
    """Stop the vector database under a search, start it again, and repair the index.

    Two hundred points are removed after the restart. They stand for chunks that were written to
    PostgreSQL while the vector database could not be reached; the repair must write exactly those.

    検索の最中にベクトル DB を止め、起動し直し、索引を直す。
    起動し直したあとに、点を 200 個消す。ベクトル DB に届かなかったあいだに PostgreSQL に書かれた
    チャンクの代わり。修復は、ちょうどその分だけを書かなければならない。
    """
    services = Services.from_settings(settings)
    retriever = services.search
    index, embedder = retriever.index, retriever.embedder
    embedder.embed(["warm up"])

    def search(connection: psycopg.Connection) -> dict:
        """One search: how it was answered, after how long, and its first hit. / 検索1回。"""
        started = time.monotonic()
        found = retriever.search(connection, SEARCH_QUESTION)
        return {
            "mode": found.mode,
            "degraded": found.degraded,
            "note": found.note,
            "seconds": round(time.monotonic() - started, 2),
            "hits": len(found.hits),
            "first_hit": found.hits[0].title if found.hits else None,
        }

    result: dict = {"question": SEARCH_QUESTION}
    with psycopg.connect(app_conninfo(settings), autocommit=True) as connection:
        if not indexer.status(connection, index).get("in_sync"):
            # Chunks written since the last indexing run: bring the index up to date before the drill.
            # 前回の索引づけのあとに書かれたチャンクがある: 訓練の前に、索引を最新にする。
            result["brought_up_to_date_first"] = indexer.sync_vectors(connection, index, embedder)
        result["index_before"] = indexer.status(connection, index)
        result["before"] = search(connection)
        try:
            docker("compose", "stop", "qdrant")
            result["index_while_down"] = indexer.status(connection, index)
            result["while_down"] = search(connection)
        finally:
            started = time.monotonic()
            docker("compose", "up", "-d", "--wait", "qdrant")
            result["seconds_to_start_again"] = round(time.monotonic() - started, 1)
        index.delete(sorted(index.stored())[:200])
        result["index_after_the_restart"] = indexer.status(connection, index)
        result["before_the_repair"] = search(connection)
        started = time.monotonic()
        result["repair"] = indexer.sync_vectors(connection, index, embedder)
        result["repair"]["seconds"] = round(time.monotonic() - started, 1)
        result["index_after_the_repair"] = indexer.status(connection, index)
        result["after"] = search(connection)
        result["same_first_hit_as_before"] = result["after"]["first_hit"] == result["before"]["first_hit"]
    services.close()
    return result


def measure_scoring(settings: Settings, folder: Path) -> list[int]:
    """Score the small dataset from the stream twice, each time in a throwaway database.

    Out: the transactions per second of the two runs.

    小さいデータセットを、ストリームから2回採点する。毎回、使い捨てのデータベースで。
    出力: 2回の、1秒あたりの取引の数。
    """
    rates = []
    for _ in range(2):
        with scratch_database(settings) as database:
            topic = new_topic(settings)
            waiting = publish(settings, folder, database, topic)
            measured = catch_up(settings, database, topic, waiting)
        rates.append(measured["transactions_per_second_while_catching_up"])
    return rates


def main() -> int:
    """Run the drills that were asked for and write the report. / 頼まれた訓練を実行し、レポートを書く。"""
    parser = argparse.ArgumentParser(
        description="Inject failures into the local stack and record what happened."
    )
    parser.add_argument("--only", choices=["stream", "llm", "vectors"], action="append")
    parser.add_argument("--report-out", type=Path, default=Path("docs/evidence/failure-drills.json"))
    parser.add_argument("--measure-scoring", type=Path, help="used by the llm drill: the dataset folder")
    args = parser.parse_args()
    if args.measure_scoring:
        print(json.dumps(measure_scoring(get_settings(), args.measure_scoring)))
        return 0
    wanted = args.only or ["stream", "llm", "vectors"]
    settings = get_settings()
    report = json.loads(args.report_out.read_text(encoding="utf-8")) if args.report_out.exists() else {}
    report["model"] = settings.llm_model
    with tempfile.TemporaryDirectory() as scratch:
        folder = Path(scratch)
        cfg = GenConfig.small()
        write(generate(cfg, synthetic_base(cfg.n_transactions * 2, cfg.seed)), cfg, folder, "synthetic-base")
        for name in wanted:
            started = time.monotonic()
            if name == "stream":
                report["stream"] = stream_drill(settings, folder)
            elif name == "llm":
                report["llm"] = llm_drill(settings, folder)
            else:
                report["vectors"] = vector_drill(settings)
            print(name, f"{time.monotonic() - started:.0f}s", json.dumps(report[name])[:3000], flush=True)
            args.report_out.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print(f"\nreport: {args.report_out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
