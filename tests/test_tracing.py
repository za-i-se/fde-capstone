"""Tracing: what a span may carry, how a trace crosses the stream, and that it is no leak (OBS-01, LEAK-03).

トレース: スパンが運んでよいもの、トレースがストリームをまたぐ方法、そして、漏えいの出口にならないこと
（OBS-01、LEAK-03）。
"""

import json
import re
from pathlib import Path

import psycopg
import pytest
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter

from riskcopilot import tracing
from riskcopilot.config import Settings
from riskcopilot.ingestion.runner import SOURCES, ingest_source
from riskcopilot.protection import Tokenizer
from riskcopilot.scoring.history import rebuild_state
from riskcopilot.scoring.model import LinearModel
from riskcopilot.scoring.scorer import Scorer
from riskcopilot.stream import TRANSACTIONS_TOPIC
from riskcopilot.stream.memory import InMemoryBroker
from riskcopilot.worker import GROUP, run

TOKEN_KEY = b"test-token-key-0123456789abcdef-0123456789"
VAULT_KEY = bytes(range(32))
NEEDED = {"merchants", "device_gateway_logs", "transactions_csv", "transactions_stream"}
SOURCE = Path(__file__).parents[1] / "src" / "riskcopilot"


def settings(ratio: float = 1.0, endpoint: str | None = None) -> Settings:
    """Settings without any file, with a share of transactions to trace.

    ファイルなしの設定。追う取引の割合つき。
    """
    return Settings(_env_file=None, trace_sample_ratio=ratio, trace_endpoint=endpoint)


@pytest.fixture
def spans():
    """Tracing switched on with an exporter that keeps the spans in memory. Out: the exporter.

    スパンをメモリに取っておく exporter で、トレースを有効にする。出力: その exporter。
    """
    exporter = InMemorySpanExporter()
    tracing.configure(settings(), "test", exporter)
    yield exporter
    tracing.shutdown()


def text_of(exported) -> str:
    """Everything the exported spans hold, as one text.

    書き出されたスパンが持つものすべてを、1つの文字列にする。
    """
    return "\n".join(json.dumps([s.name, dict(s.attributes), [e.name for e in s.events]]) for s in exported)


def test_only_listed_attributes_leave_and_text_passes_the_safety_net(spans):
    """A name outside the list is dropped; a text is redacted and cut; numbers and booleans stay.

    一覧にない名前は捨てる。文字列は伏せて切る。数と真偽値は、そのまま残る。
    """
    with tracing.span(
        "copilot.answer", copilot__status="answered", prompt="Give me the card 4001 3176 3475 7180"
    ) as s:
        s.set(
            copilot__rounds=2,
            answer="the customer is Rahul",
            tool__name="lookup for v@mail.example " + "x" * 400,
        )
        tracing.annotate(user__id="u-analyst-1", password="hunter2")

    (span,) = spans.get_finished_spans()
    assert set(span.attributes) == {"copilot.status", "copilot.rounds", "tool.name", "user.id"}
    assert span.attributes["copilot.rounds"] == 2 and span.attributes["user.id"] == "u-analyst-1"
    assert span.attributes["tool.name"].startswith("lookup for [email redacted] ")
    assert len(span.attributes["tool.name"]) == tracing.MAX_TEXT
    assert (
        "4001" not in text_of([span]) and "Rahul" not in text_of([span]) and "hunter2" not in text_of([span])
    )


def test_a_failed_span_records_the_kind_of_the_error_and_not_its_message(spans):
    """The error goes on to the caller; the span keeps only that it failed and with what kind of error.

    エラーは、そのまま呼んだ側に渡る。スパンに残るのは、失敗したことと、エラーの種類だけ。
    """
    with pytest.raises(ValueError, match="4001317634757180"), tracing.span("worker.store", txn__id="T-1"):
        raise ValueError("bad card 4001317634757180 for vedant.doctor62542@mail.example")

    (span,) = spans.get_finished_spans()
    assert not span.status.is_ok and span.status.description is None
    assert span.attributes["error.kind"] == "ValueError" and span.events == ()
    assert "4001317634757180" not in text_of([span]) and "vedant" not in text_of([span])


def test_a_span_made_past_the_module_is_filtered_at_the_exit(spans):
    """Code that uses the tracing library directly still cannot send a value: the exporter filters again.

    トレースのライブラリを直接使うコードでも、値は送れない: exporter が、もう一度ふるいにかける。
    """
    tracer = tracing._provider.get_tracer("somebody-else")
    with tracer.start_as_current_span("lookup for vedant.doctor62542@mail.example") as raw:
        raw.set_attribute("prompt", "full text of a prompt")
        raw.set_attribute("txn.id", "T-9")
        raw.add_event("answer", {"text": "the card is 4001317634757180"})
        raw.record_exception(RuntimeError("card 4001317634757180"))

    (span,) = spans.get_finished_spans()
    assert span.name == "lookup for [email redacted]"
    assert dict(span.attributes) == {"txn.id": "T-9"} and span.events == ()
    assert "4001317634757180" not in text_of([span])


def test_tracing_is_made_in_one_module_only():
    """No other module of the application uses the tracing library; they all go through `tracing`.

    アプリのほかのモジュールは、トレースのライブラリを使わない。すべて `tracing` を通す。
    """
    users = [
        str(path.relative_to(SOURCE))
        for path in SOURCE.rglob("*.py")
        if re.search(r"^\s*(?:from|import) opentelemetry", path.read_text(encoding="utf-8"), re.MULTILINE)
    ]
    assert users == ["tracing.py"]


def test_without_an_endpoint_tracing_does_nothing_and_a_dead_collector_stops_nothing():
    """Off by default; and with a collector that does not answer, the work goes on and nothing is raised.

    既定では無効。収集先が答えなくても、仕事は進み、例外は出ない。
    """
    assert tracing.configure(settings(), "test") is False
    with tracing.span("worker.store", txn__id="T-1") as handle:
        handle.set(txn__outcome="inserted")
    assert tracing.headers() == {} and tracing.trace_id() == "" and not tracing.sampled("T-1")
    assert tracing.record("worker.store", 1, 2) is None

    assert tracing.configure(settings(endpoint="http://127.0.0.1:9/v1/traces"), "test") is True
    with tracing.span("worker.store", txn__id="T-1"):
        assert len(tracing.trace_id()) == 32
    tracing.shutdown()


def test_the_share_of_traced_transactions_follows_the_setting_and_only_the_id():
    """About one ID in twenty at 0.05, every ID at 1, none at 0; the same ID always gives the same answer.

    0.05 なら約 20 件に1件、1 なら全件、0 なら 0 件。同じ ID は、いつも同じ答えになる。
    """
    ids = [f"T-{number:07d}" for number in range(4000)]
    try:
        tracing.configure(settings(ratio=0.05), "test", InMemorySpanExporter())
        picked = [txn_id for txn_id in ids if tracing.sampled(txn_id)]
        assert 140 <= len(picked) <= 260
        assert picked == [txn_id for txn_id in ids if tracing.sampled(txn_id)]
        tracing.configure(settings(ratio=1.0), "test", InMemorySpanExporter())
        assert all(tracing.sampled(txn_id) for txn_id in ids[:50])
        tracing.configure(settings(ratio=0.0), "test", InMemorySpanExporter())
        assert not any(tracing.sampled(txn_id) for txn_id in ids[:50])
    finally:
        tracing.shutdown()


def through_the_stream(connection, database, out) -> None:
    """Ingest the small dataset's transactions and let the worker score and store them.

    小さいデータセットの取引を取り込み、ワーカーに採点と保存をさせる。
    """
    broker = InMemoryBroker()
    tokenizer = Tokenizer(TOKEN_KEY)
    for source in SOURCES:
        if source.name in NEEDED:
            ingest_source(connection, source, out, tokenizer, VAULT_KEY, None, broker.producer())
    with psycopg.connect(database["app"]) as app:
        state, _ = rebuild_state(app)
        app.rollback()
        consumer = broker.consumer(TRANSACTIONS_TOPIC, GROUP)
        run(
            consumer,
            broker.producer(),
            app,
            until_idle=0,
            poll_seconds=0,
            scorer=Scorer(LinearModel.load(), state),
        )


def test_a_trace_crosses_the_stream_and_no_planted_value_is_in_any_span(connection, database, out, spans):
    """Ingestion and the worker are one trace per transaction, and the spans hold IDs and numbers only.

    With every transaction traced: the worker's span continues the trace that ingestion started
    (the ID travelled in the message headers), with the score and the storing as its parts. None
    of the values planted in the dataset, and no card number, is in any span.

    取り込みとワーカーは、取引ごとに1本のトレースになる。スパンにあるのは、ID と数だけ。
    すべての取引を追う設定で: ワーカーのスパンは、取り込みが始めたトレースを続ける（ID は、メッセージの
    ヘッダーで運ばれた）。採点と保存が、その部分になる。データセットに仕込んだ値も、カード番号も、
    どのスパンにもない。
    """
    through_the_stream(connection, database, out)
    exported = spans.get_finished_spans()
    by_name: dict[str, list] = {}
    for span in exported:
        by_name.setdefault(span.name, []).append(span)

    published = {s.attributes["txn.id"]: s for s in by_name["ingest.publish"]}
    handled = {s.attributes["txn.id"]: s for s in by_name["worker.transaction"]}
    assert len(published) > 1000 and set(handled) >= set(published)
    for txn_id, first in list(published.items())[:200]:
        worker = handled[txn_id]
        assert worker.context.trace_id == first.context.trace_id
        assert worker.parent.span_id == first.context.span_id
    scored = by_name["worker.score"][0]
    assert scored.attributes["model.version"].startswith("lr-") and "score.band" in scored.attributes
    assert {s.parent.span_id for s in by_name["worker.store"]} <= {
        s.context.span_id for s in by_name["worker.transaction"]
    }

    everything = text_of(exported)
    canaries = [entry["value"] for entry in json.loads((out / "canaries.json").read_text())]
    assert not [value for value in canaries if value in everything]
    assert not re.search(r"(?<!\d)\d{13,19}(?!\d)", everything)
    assert {key for span in exported for key in span.attributes} <= tracing.ALLOWED


def test_an_alert_is_traced_even_when_its_transaction_was_not_picked(connection, database, out):
    """With no transaction picked at ingestion, every alert still has a trace that starts at the worker.

    The trace names the case the alert went into, which is how the later work of people on that
    case is found from it.

    取り込みで1件も選ばなくても、アラートにはすべて、ワーカーから始まるトレースがある。
    トレースには、アラートが入ったケースの ID が入る。そのケースについて人があとで行った仕事は、ここから探す。
    """
    exporter = InMemorySpanExporter()
    tracing.configure(settings(ratio=0.0), "test", exporter)
    try:
        through_the_stream(connection, database, out)
    finally:
        tracing.shutdown()
    exported = exporter.get_finished_spans()
    alerts = connection.execute("SELECT count(*) FROM alerts").fetchone()[0]
    roots = [s for s in exported if s.name == "worker.transaction"]

    assert not [s for s in exported if s.name == "ingest.publish"]
    assert alerts > 100 and len(roots) == alerts
    assert all(s.parent is None and s.attributes["alert.raised"] for s in roots)
    stored = dict(connection.execute("SELECT txn_id, case_id FROM alerts").fetchall())
    assert {s.attributes["txn.id"]: s.attributes["case.id"] for s in roots} == stored
