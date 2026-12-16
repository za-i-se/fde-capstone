"""Transactions end to end: ingestion publishes protected events, the worker stores them.

The stream is the in-memory stand-in and the database is a real PostgreSQL. The worker connects
as the application role, as it does in the running system.

取引を最初から最後まで確かめる: 取り込みが保護したイベントを出し、ワーカーがそれを保存する。

ストリームはメモリ上の代役、データベースは本物の PostgreSQL。ワーカーは、実際に動くときと同じく、
アプリ用の役割でつなぐ。
"""

import json
import shutil
import subprocess
import sys
import time

import pandas as pd
import psycopg
import pytest
from confluent_kafka.admin import AdminClient

from datagen.build import stream_event
from riskcopilot.ingestion.mapping import to_transaction_from_csv, to_transaction_from_stream
from riskcopilot.ingestion.runner import SOURCES, IngestionAborted, ingest_source
from riskcopilot.models import TransactionEvent
from riskcopilot.protection import InMemoryVault, Protector, Tokenizer, withhold_text
from riskcopilot.stream import TRANSACTIONS_DEAD_LETTERS, TRANSACTIONS_TOPIC
from riskcopilot.stream.memory import InMemoryBroker
from riskcopilot.worker import GROUP, run

TOKEN_KEY = b"test-token-key-0123456789abcdef-0123456789"
VAULT_KEY = bytes(range(32))
TRANSACTION_SOURCES = [source for source in SOURCES if source.sink == "stream"]


def publish(connection, data, broker) -> dict:
    """Ingest both transaction files into the broker and return the reports by source name.

    取引のファイル2つをブローカーに取り込み、ソース名ごとの結果を返す。
    """
    producer = broker.producer()
    tokenizer = Tokenizer(TOKEN_KEY)
    return {
        source.name: ingest_source(connection, source, data, tokenizer, VAULT_KEY, None, producer)
        for source in TRANSACTION_SOURCES
    }


def work(database, broker, group: str = GROUP, consumer=None):
    """Run the worker as the application role until the topic is empty, and return its report.

    アプリ用の役割でワーカーを動かし、トピックが空になるまで処理して、その結果を返す。
    """
    with psycopg.connect(database["app"]) as app:
        return run(
            consumer or broker.consumer(TRANSACTIONS_TOPIC, group),
            broker.producer(),
            app,
            until_idle=0,
            batch=250,
            # These tests count commits by messages; the time limit of a commit has tests of its own.
            # ここのテストは、確定をメッセージの数で数える。確定の時間の上限には、専用のテストがある。
            max_wait=None,
            poll_seconds=0,
        )


def test_csv_row_and_stream_event_of_one_transaction_become_the_same_event(batch):
    """The two shapes of the same transaction give identical events, apart from the channel (ING-11).

    同じ取引の2つの形は、channel を除いて、まったく同じイベントになる（ING-11）。
    """
    protector = Protector(Tokenizer(TOKEN_KEY), InMemoryVault(VAULT_KEY), withhold_text)
    for method in ("card", "upi", "wallet", "netbanking"):
        row = batch[batch["payment_method"] == method].iloc[0].to_dict()
        as_stream = stream_event(row | {"amount": float(row["amount"])})
        from_csv = to_transaction_from_csv(protector.protect("transactions_csv", row).fields)
        from_stream = to_transaction_from_stream(protector.protect("transactions_stream", as_stream).fields)

        assert from_csv.model_dump(exclude={"channel"}) == from_stream.model_dump(exclude={"channel"})
        assert (from_csv.channel, from_stream.channel) == ("batch", "stream")


def test_every_transaction_is_published_once_and_stored_once(connection, database, out):
    """All transactions of both files reach the table, with the counts of the manifest.

    2つのファイルの取引がすべて表に届き、件数が manifest と合う。
    """
    counts = json.loads((out / "manifest.json").read_text())["counts"]
    broker = InMemoryBroker()
    reports = publish(connection, out, broker)
    report = work(database, broker)
    by_channel = dict(connection.execute("SELECT channel, count(*) FROM transactions GROUP BY 1").fetchall())

    assert reports["transactions_csv"].inserted == counts["transactions_batch_csv"]
    assert reports["transactions_stream"].inserted == counts["transactions_stream_jsonl"]
    assert len(broker.topics[TRANSACTIONS_TOPIC]) == counts["transactions"]
    assert (report.received, report.stored, report.duplicates) == (
        counts["transactions"],
        counts["transactions"],
        0,
    )
    assert by_channel == {
        "batch": counts["transactions_batch_csv"],
        "stream": counts["transactions_stream_jsonl"],
    }


def test_nothing_planted_is_on_the_stream_or_in_the_transactions_table(connection, database, out):
    """The sink check for the stream: no planted value in any message, nor in what the worker stored.

    Every message is also a valid event of tokens (the model would reject a clear value).

    ストリームという出口の検査: 仕込んだ値は、どのメッセージにも、ワーカーが保存したものにもない。

    どのメッセージも、トークンだけの正しいイベントになっている（平文の値なら、型が拒否する）。
    """
    canaries = [c["value"] for c in json.loads((out / "canaries.json").read_text())]
    broker = InMemoryBroker()
    publish(connection, out, broker)
    work(database, broker)
    on_stream = b"\n".join(message.value for message in broker.topics[TRANSACTIONS_TOPIC]).decode()
    stored = "\n".join(row[0] for row in connection.execute("SELECT t::text FROM transactions t"))
    events = [TransactionEvent.model_validate_json(m.value) for m in broker.topics[TRANSACTIONS_TOPIC]]

    assert [value for value in canaries if value in on_stream] == []
    assert [value for value in canaries if value in stored] == []
    assert all(e.card_token is None or e.card_token.startswith("PAN_") for e in events)
    assert not {"card_number", "card_cvv", "cvv", "card_expiry"} & set(json.loads(on_stream.split("\n")[0]))


def test_tokens_on_the_stream_are_known_to_the_database_first(connection, out):
    """The mask of every token in a published event is already committed when the event is published.

    出したイベントに入っているトークンのマスクは、イベントを出した時点で、すでに確定している。
    """
    broker = InMemoryBroker()
    publish(connection, out, broker)
    event = json.loads(broker.topics[TRANSACTIONS_TOPIC][0].value)
    # Subnet and family tokens stand for a group of values; they have no mask and nothing to unmask.
    # サブネットと系列のトークンは、値のまとまりを表す。マスクはなく、解除するものもない。
    groups = ("NET_", "DVF_", "EMS_", "PHB_")
    tokens = [v for k, v in event.items() if k.endswith("_token") and v and not v.startswith(groups)]
    known = {row[0] for row in connection.execute("SELECT token FROM token_masks")}

    assert tokens
    assert set(tokens) <= known


def test_events_delivered_again_do_not_become_second_rows(connection, database, out):
    """Publishing the files again, and replaying the whole topic as a new group, add no row (RES-06).

    ファイルをもう一度出しても、新しいグループとしてトピック全体を再生しても、行は増えない（RES-06）。
    """
    broker = InMemoryBroker()
    publish(connection, out, broker)
    first = work(database, broker)
    publish(connection, out, broker)
    second = work(database, broker)
    replay = work(database, broker, group="replay-from-the-start")
    rows = connection.execute("SELECT count(*), count(DISTINCT txn_id) FROM transactions").fetchone()

    assert (second.stored, second.duplicates) == (0, first.stored)
    assert (replay.received, replay.stored) == (2 * first.stored, 0)
    assert rows == (first.stored, first.stored)


class CrashingConsumer:
    """A consumer whose first offset commit fails, as if the worker died right after the database commit.

    最初の offset の確定が失敗する consumer。データベースを確定した直後にワーカーが落ちた場合の再現。
    """

    def __init__(self, inner) -> None:
        """Wrap a real consumer.

        本物の consumer を包む。
        """
        self._inner = inner

    def poll(self, timeout):
        """Pass through.

        そのまま渡す。
        """
        return self._inner.poll(timeout)

    def commit(self, message) -> None:
        """Fail instead of committing.

        確定せずに失敗する。
        """
        raise ConnectionError("the worker lost its connection to the broker")

    def close(self) -> None:
        """Pass through.

        そのまま渡す。
        """
        self._inner.close()


def test_crash_between_the_two_commits_loses_nothing_and_duplicates_nothing(connection, database, out):
    """The worker dies after committing 250 rows but before committing the offset; the restart finishes.

    Afterwards every transaction is stored exactly once (NFR-16, NFR-17).

    ワーカーが、250 行を確定したあと、offset を確定する前に落ちる。再起動したワーカーが最後までやり遂げる。

    そのあと、すべての取引が、ちょうど1回ずつ保存されている（NFR-16、NFR-17）。
    """
    total = json.loads((out / "manifest.json").read_text())["counts"]["transactions"]
    broker = InMemoryBroker()
    publish(connection, out, broker)

    with pytest.raises(ConnectionError):
        work(database, broker, consumer=CrashingConsumer(broker.consumer(TRANSACTIONS_TOPIC, GROUP)))
    after_crash = connection.execute("SELECT count(*) FROM transactions").fetchone()[0]
    restarted = work(database, broker)
    rows = connection.execute("SELECT count(*), count(DISTINCT txn_id) FROM transactions").fetchone()

    assert after_crash == 250
    assert (restarted.received, restarted.stored, restarted.duplicates) == (total, total - 250, 250)
    assert rows == (total, total)


class SlowStream:
    """A consumer that hands over a few messages a few milliseconds apart and counts the commits.

    メッセージを数件、数ミリ秒おきに渡し、確定の回数を数える consumer。
    """

    def __init__(self, inner, messages: int, apart: float) -> None:
        """Wrap a real consumer; stop after `messages`. / 本物の consumer を包む。`messages` 件で止める。"""
        self._inner, self._left, self._apart = inner, messages, apart
        self.commits = 0

    def poll(self, timeout):
        """The next message after a short pause, or None when the allowance is used up.

        少し待ってから、次のメッセージを渡す。決めた件数を渡し終えたら None。
        """
        if self._left == 0:
            return None
        self._left -= 1
        time.sleep(self._apart)
        return self._inner.poll(timeout)

    def commit(self, message) -> None:
        """Count, then commit. / 数えてから、確定する。"""
        self.commits += 1
        self._inner.commit(message)


def slow_run(database, broker, group: str, **options):
    """Run the worker on 40 messages that arrive 5 ms apart. Out: the report and the number of commits.

    5 ms おきに届く 40 件のメッセージに対して、ワーカーを動かす。出力: 結果と、確定の回数。
    """
    stream = SlowStream(broker.consumer(TRANSACTIONS_TOPIC, group), 40, 0.005)
    with psycopg.connect(database["app"]) as app:
        report = run(stream, broker.producer(), app, until_idle=0, batch=250, poll_seconds=0, **options)
    return report, stream.commits


def test_transaction_on_a_slow_stream_is_committed_without_waiting_for_a_full_batch(
    connection, database, out
):
    """With the time limit, 40 messages over 0.2 seconds are committed in several steps; without it, in one.

    Found in the load test: at 290 transactions a second a batch of 500 took 1.7 seconds to fill,
    and every transaction waited for it although the worker was idle (docs/evidence/load-test.json).

    時間の上限があると、0.2 秒かけて届く 40 件は、何回かに分けて確定される。上限がないと、1回にまとまる。

    負荷テストで見つけた: 1秒に 290 件のとき、500 件のまとまりが埋まるのに 1.7 秒かかり、ワーカーが暇でも、
    どの取引もそれを待っていた（docs/evidence/load-test.json）。
    """
    broker = InMemoryBroker()
    publish(connection, out, broker)

    waited, one_commit = slow_run(database, broker, "without-limit", max_wait=None)
    limited, several_commits = slow_run(database, broker, "with-limit", max_wait=0.02)

    assert (waited.received, one_commit) == (40, 1)
    assert limited.received == 40 and several_commits >= 3


def test_worker_reports_every_message_once_and_only_after_its_row_can_be_read(connection, database, out):
    """`on_commit` gets each message exactly once, and by then another connection sees its transaction.

    The load test measures a transaction's delay from this call, so the call must not come early.

    `on_commit` は、メッセージごとにちょうど1回呼ばれ、その時点で、別の接続からその取引が見える。

    負荷テストは、この呼び出しから取引の遅延を測る。だから、呼び出しが早すぎてはいけない。
    """
    broker = InMemoryBroker()
    publish(connection, out, broker)
    reported, visible = [], []

    def committed(messages) -> None:
        """Note the messages and how many rows another connection can read now.

        メッセージと、いま別の接続から読める行の数を控える。
        """
        reported.extend((message.partition, message.offset) for message in messages)
        with psycopg.connect(database["app"]) as other:
            visible.append(other.execute("SELECT count(*) FROM transactions").fetchone()[0])

    with psycopg.connect(database["app"]) as app:
        report = run(
            broker.consumer(TRANSACTIONS_TOPIC, "reporting"), broker.producer(), app, until_idle=0, batch=250,
            poll_seconds=0, max_wait=None, on_commit=committed,
        )  # fmt: skip

    assert len(reported) == len(set(reported)) == report.received
    assert visible == sorted(visible) and visible[-1] == report.stored
    assert visible[0] == 250


def test_message_that_is_not_an_event_goes_to_the_dead_letters_and_the_rest_is_stored(connection, database):
    """A broken message and one with a clear card number are set aside; the valid event is stored.

    壊れたメッセージと、平文のカード番号が入ったメッセージは脇に置かれ、正しいイベントは保存される。
    """
    valid = TransactionEvent(
        txn_id="T-0000001",
        occurred_at="2026-11-12T22:42:24Z",
        amount="17900.01",
        currency="INR",
        payment_method="card",
        txn_type="payment",
        txn_kind="purchase",
        card_token="PAN_aaaaaaaaaaaaaaaa",
        customer_ref="CUST-12345678",
        merchant_id="M-20025",
        channel="stream",
    )
    with_clear_card = valid.model_dump(mode="json") | {
        "txn_id": "T-0000002",
        "card_token": "4226059266691076",
    }
    broker = InMemoryBroker()
    producer = broker.producer()
    producer.publish(TRANSACTIONS_TOPIC, "CUST-1", b"{not json")
    producer.publish(TRANSACTIONS_TOPIC, "CUST-1", json.dumps(with_clear_card).encode())
    producer.publish(TRANSACTIONS_TOPIC, "CUST-12345678", valid.model_dump_json().encode())

    report = work(database, broker)

    assert (report.received, report.stored, report.dead_letters) == (3, 1, 2)
    assert len(broker.topics[TRANSACTIONS_DEAD_LETTERS]) == 2
    assert connection.execute("SELECT txn_id FROM transactions").fetchall() == [("T-0000001",)]
    assert broker.committed[(TRANSACTIONS_TOPIC, GROUP)] == 3


def test_file_with_an_unknown_column_publishes_nothing(connection, out, tmp_path):
    """A transaction file that must be stopped puts no event on the stream.

    止めなければならない取引のファイルは、ストリームにイベントを1件も出さない。
    """
    data = tmp_path / "data"
    shutil.copytree(out, data)
    rows = pd.read_csv(data / "transactions.csv", dtype=str, keep_default_na=False)
    rows["loyalty_number"] = "12345"
    rows.to_csv(data / "transactions.csv", index=False)
    broker = InMemoryBroker()

    with pytest.raises(IngestionAborted, match="loyalty_number"):
        publish(connection, data, broker)

    assert broker.topics.get(TRANSACTIONS_TOPIC, []) == []
    assert connection.execute("SELECT count(*) FROM vault.entries").fetchone() == (0,)


def test_worker_does_not_load_ingestion_or_a_language_model():
    """The worker's process never contains the code that reads clear data (design principle 2).

    ワーカーのプロセスには、平文のデータを読むコードが入らない（設計の原則2）。
    """
    code = (
        "import sys, riskcopilot.worker; "
        "print(sorted(m for m in sys.modules if m.split('.')[0] in ('presidio_analyzer', 'spacy') "
        "or m.startswith('riskcopilot.ingestion')))"
    )
    loaded = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, check=True)  # noqa: S603

    assert loaded.stdout.strip() == "[]"


class OwnTopics:
    """A producer that sends to topics with a prefix of its own, so that a test has the broker to itself.

    自分専用の接頭辞を付けたトピックに送る producer。テストが、ブローカーをほかと分けて使えるようにする。
    """

    def __init__(self, inner, prefix: str) -> None:
        """Wrap a real producer.

        本物の producer を包む。
        """
        self._inner = inner
        self._prefix = prefix

    def publish(self, topic: str, key: str, value: bytes) -> None:
        """Publish to the prefixed topic.

        接頭辞を付けたトピックに送る。
        """
        self._inner.publish(self._prefix + topic, key, value)

    def flush(self) -> None:
        """Pass through.

        そのまま渡す。
        """
        self._inner.flush()


def test_whole_path_on_the_real_broker_stores_and_scores_once(connection, database, out, bootstrap):
    """Ingestion publishes to Redpanda, the worker consumes, scores and stores; a replay adds nothing.

    The same path as the tests above, on the real broker instead of the in-memory stand-in:
    protected events only, every transaction stored and scored once, the group's offset kept by
    the broker, and a new group that reads everything again without creating a second row.

    取り込みが Redpanda に出し、ワーカーが受け取って採点し、保存する。再生しても何も増えない。

    上のテストと同じ流れを、メモリ上の代役ではなく本物のブローカーで確かめる: 流れるのは保護した
    イベントだけ、すべての取引が1回ずつ保存・採点され、グループの位置はブローカーが覚えていて、
    新しいグループが全部を読み直しても2つ目の行はできない。
    """
    import uuid

    from riskcopilot.scoring.history import rebuild_state
    from riskcopilot.scoring.model import LinearModel
    from riskcopilot.scoring.scorer import Scorer
    from riskcopilot.stream.kafka import KafkaConsumer, KafkaProducer, ensure_topics

    prefix = f"test-{uuid.uuid4().hex[:8]}."
    topic = prefix + TRANSACTIONS_TOPIC
    ensure_topics(bootstrap, [topic, prefix + TRANSACTIONS_DEAD_LETTERS])
    total = json.loads((out / "manifest.json").read_text())["counts"]["transactions"]
    canaries = [c["value"] for c in json.loads((out / "canaries.json").read_text())]
    producer = OwnTopics(KafkaProducer(bootstrap), prefix)
    tokenizer = Tokenizer(TOKEN_KEY)
    for source in TRANSACTION_SOURCES:
        ingest_source(connection, source, out, tokenizer, VAULT_KEY, None, producer)

    def worker(group: str):
        """Run one worker on the real broker until it has been idle for a while; return its report.

        本物のブローカーに対してワーカーを1つ動かし、しばらく何も来なくなったら、その結果を返す。
        """
        consumer = KafkaConsumer(bootstrap, topic, group)
        try:
            with psycopg.connect(database["app"]) as app:
                state, _ = rebuild_state(app)
                app.rollback()
                scorer = Scorer(LinearModel.load(), state)
                return run(
                    consumer, OwnTopics(KafkaProducer(bootstrap), prefix), app, until_idle=8, scorer=scorer
                )
        finally:
            consumer.close()

    first = worker("workers")
    again = worker("workers")
    replay = worker("replay-from-the-start")
    rows = connection.execute(
        "SELECT count(*), count(DISTINCT t.txn_id), count(s.txn_id) "
        "FROM transactions t LEFT JOIN scores s USING (txn_id)"
    ).fetchone()
    reader = KafkaConsumer(bootstrap, topic, "leak-check")
    on_stream = []
    while (message := reader.poll(8.0 if not on_stream else 1.0)) is not None:
        on_stream.append(message.value)
    reader.close()
    text = b"\n".join(on_stream).decode()

    assert (first.received, first.stored, first.dead_letters) == (total, total, 0)
    assert again.received == 0
    assert (replay.received, replay.stored, replay.duplicates) == (total, 0, total)
    assert rows == (total, total, total)
    assert len(on_stream) == total
    assert [value for value in canaries if value in text] == []


def test_terminated_worker_leaves_its_group_so_that_the_next_one_reads_at_once(
    connection, database, bootstrap
):
    """The real worker, started as in production and ended with SIGTERM, hands its partition over at once.

    Found in the bad-release drill: a worker that died without leaving its group kept the
    partition for 45 seconds, and the worker of the release rolled back to scored nothing until then.

    本番と同じように起動した本物のワーカーを SIGTERM で終わらせると、partition はすぐに次へ渡る。

    悪いリリースの訓練で見つけた: グループを抜けずに死んだワーカーは、partition を 45 秒握り続け、
    戻した先のリリースのワーカーは、そのあいだ何も採点できなかった。
    """
    import os
    import signal
    import uuid

    from psycopg.conninfo import conninfo_to_dict

    from riskcopilot.stream.kafka import KafkaConsumer, KafkaProducer

    app = conninfo_to_dict(database["app"])
    topic = f"test-{uuid.uuid4().hex[:8]}.transactions"
    environment = os.environ | {
        "POSTGRES_DB": app["dbname"],
        "APP_DB_USER": app["user"],
        "APP_DB_PASSWORD": app["password"],
        "TRANSACTIONS_TOPIC": topic,
        "RELEASE_MANIFEST": "",
    }
    worker = subprocess.Popen(  # noqa: S603 - this interpreter, this project's worker
        [sys.executable, "-m", "riskcopilot.worker"], env=environment, stderr=subprocess.PIPE, text=True
    )
    try:
        producer = KafkaProducer(bootstrap)
        producer.publish(topic, "k", b"not an event")
        producer.flush()
        deadline = time.monotonic() + 60
        # Subscribe only once the worker has made the dead-letter topic: a subscription to a topic
        # that does not exist yet fails at once. It reads from the start, so nothing is missed.
        # ワーカーが dead-letter の topic を作ってから購読する: まだない topic の購読は、すぐ失敗する。
        # 先頭から読むので、取りこぼしはない。
        admin = AdminClient({"bootstrap.servers": bootstrap})
        while f"{topic}.dead-letters" not in admin.list_topics(timeout=5).topics:
            assert worker.poll() is None and time.monotonic() < deadline, "the worker did not read in time"
            time.sleep(0.5)
        set_aside = KafkaConsumer(bootstrap, f"{topic}.dead-letters", f"reader-{uuid.uuid4().hex[:6]}")
        while set_aside.poll(1) is None:
            assert worker.poll() is None and time.monotonic() < deadline, "the worker did not read in time"
        set_aside.close()

        worker.send_signal(signal.SIGTERM)
        assert worker.wait(20) == 0
        producer.publish(topic, "k", b"for the next worker")
        producer.flush()
        following = KafkaConsumer(bootstrap, topic, GROUP)
        began = time.monotonic()
        handed_over = following.poll(20)
        waited = time.monotonic() - began
        following.close()
    finally:
        if worker.poll() is None:
            worker.kill()

    assert handed_over is not None and handed_over.value == b"for the next worker"
    assert waited < 20
