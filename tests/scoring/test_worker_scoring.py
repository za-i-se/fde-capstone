"""Scoring inside the worker, with a real PostgreSQL and the in-memory stream.

本物の PostgreSQL とメモリ上のストリームを使って、ワーカーの中での採点を確かめる。
"""

import psycopg
import pytest

from riskcopilot.ingestion.runner import SOURCES, ingest_source
from riskcopilot.protection import Tokenizer
from riskcopilot.scoring.features import FeatureState
from riskcopilot.scoring.history import load_declines, rebuild_state
from riskcopilot.scoring.model import LinearModel
from riskcopilot.scoring.rescore import rescore
from riskcopilot.scoring.scorer import Scorer
from riskcopilot.stream import TRANSACTIONS_TOPIC
from riskcopilot.stream.memory import InMemoryBroker
from riskcopilot.worker import GROUP, run

TOKEN_KEY = b"test-token-key-0123456789abcdef-0123456789"
VAULT_KEY = bytes(range(32))
NEEDED = {"merchants", "device_gateway_logs", "transactions_csv", "transactions_stream"}


@pytest.fixture
def broker(connection, out):
    """A broker holding every transaction of the small dataset; the gateway log is in the database.

    小さいデータセットの取引がすべて入ったブローカー。ゲートウェイのログは、データベースに入っている。
    """
    broker = InMemoryBroker()
    tokenizer = Tokenizer(TOKEN_KEY)
    for source in SOURCES:
        if source.name in NEEDED:
            ingest_source(connection, source, out, tokenizer, VAULT_KEY, None, broker.producer())
    return broker


def work(database, broker, limit: int | None = None, metrics=None):
    """Run a freshly started worker (history rebuilt from the database) until the topic is empty.

    With `limit`, only that many further messages exist for it, as if the rest had not arrived yet.

    起動したばかりのワーカー（履歴はデータベースから作り直す）を、トピックが空になるまで動かす。

    `limit` を渡すと、その数のメッセージだけがあるものとして動く。残りは、まだ届いていない扱い。
    """
    visible = broker
    if limit is not None:
        visible = InMemoryBroker()
        visible.topics = {TRANSACTIONS_TOPIC: broker.topics[TRANSACTIONS_TOPIC][:limit]}
        visible.committed = broker.committed
    with psycopg.connect(database["app"]) as app:
        state, _ = rebuild_state(app)
        app.rollback()
        scorer = Scorer(LinearModel.load(), state)
        return run(
            visible.consumer(TRANSACTIONS_TOPIC, GROUP),
            visible.producer(),
            app,
            until_idle=0,
            batch=200,
            # These tests count commits by messages; the time limit of a commit has tests of its own.
            # ここのテストは、確定をメッセージの数で数える。確定の時間の上限には、専用のテストがある。
            max_wait=None,
            poll_seconds=0,
            scorer=scorer,
            metrics=metrics,
        )


def all_scores(connection) -> dict:
    """Every stored score as {transaction ID: (score, band, reason codes)}.

    保存されているすべてのスコアを、{取引 ID:（スコア、区分、理由コード）} として返す。
    """
    rows = connection.execute("SELECT txn_id, score, band, reason_codes FROM scores").fetchall()
    return {txn_id: (score, band, tuple(codes)) for txn_id, score, band, codes in rows}


def test_every_stored_transaction_has_a_score_with_a_reason(connection, database, broker):
    """After the worker ran: one score per transaction, never without a reason code; alerts match the bands.

    ワーカーが動いたあと: 取引1件につきスコアが1つあり、理由コードのないものはない。アラートは区分と合う。
    """
    report = work(database, broker)
    unscored = connection.execute(
        "SELECT count(*) FROM transactions t "
        "WHERE NOT EXISTS (SELECT 1 FROM scores s WHERE s.txn_id = t.txn_id)"
    ).fetchone()[0]
    scores = all_scores(connection)
    alerts = dict(connection.execute("SELECT txn_id, band FROM alerts").fetchall())
    raised = connection.execute(
        "SELECT count(*) FROM alerts a JOIN transactions t USING (txn_id) WHERE a.raised_at = t.occurred_at"
    ).fetchone()[0]

    assert report.stored == len(scores) > 1000
    assert unscored == 0
    assert all(codes for _, _, codes in scores.values())
    assert alerts == {txn: band for txn, (_, band, _) in scores.items() if band != "none"}
    assert report.alerts == len(alerts) == raised > 0
    assert {"R_CARD_TESTING", "R_REPEAT_AMOUNT"} <= {
        code for _, _, codes in scores.values() for code in codes
    }


def test_redelivered_transactions_are_not_scored_twice(connection, database, broker):
    """Replaying the whole topic adds no score and no alert, and changes none.

    トピック全体を再生しても、スコアもアラートも増えず、変わりもしない。
    """
    work(database, broker)
    before = all_scores(connection)
    broker.committed.clear()

    report = work(database, broker)

    assert (report.stored, report.alerts, report.duplicates) == (0, 0, len(before))
    assert all_scores(connection) == before
    assert connection.execute("SELECT count(*) FROM alerts").fetchone()[0] == sum(
        band != "none" for _, band, _ in before.values()
    )


def test_restart_in_the_middle_gives_the_same_scores(connection, database, broker):
    """A worker that stops halfway and starts again scores the rest exactly as if it had never stopped.

    The second worker rebuilds its history from the database, not from memory.

    途中で止まって起動し直したワーカーは、残りを、止まらなかった場合とまったく同じように採点する。

    2つ目のワーカーは、履歴を、メモリからではなくデータベースから作り直す。
    """
    work(database, broker)
    uninterrupted = all_scores(connection)
    connection.execute("TRUNCATE alerts, scores, cases, transactions CASCADE")
    connection.commit()
    broker.committed.clear()

    first = work(database, broker, limit=len(uninterrupted) // 2)
    second = work(database, broker)

    assert first.stored == len(uninterrupted) // 2
    assert second.stored == len(uninterrupted) - first.stored
    assert all_scores(connection) == uninterrupted


def test_rescoring_from_the_database_reproduces_the_workers_scores(connection, database, broker):
    """Scoring everything again in time order gives what the worker gave event by event.

    This is also what makes training honest: features built from stored history equal live ones.

    すべてを時刻の順に採点し直すと、ワーカーが1件ずつ出した結果と同じになる。

    訓練がごまかしのないものになるのも、このおかげ: 保存された履歴から作る特徴量は、本番のものと等しい。
    """
    work(database, broker)
    live = all_scores(connection)

    result = rescore(connection, LinearModel.load())

    assert all_scores(connection) == live
    assert result["transactions"] == len(live)
    assert result["alerts"] == sum(band != "none" for _, band, _ in live.values())
    assert 0 < result["latency_ms"]["p50"] <= result["latency_ms"]["p99"] < 100


def test_database_refuses_a_score_without_a_reason_code(connection, database, broker):
    """Even faulty code cannot store a score with an empty list of reasons (FRD-02).

    不具合のあるコードでも、理由のリストが空のスコアは保存できない（FRD-02）。
    """
    work(database, broker, limit=1)
    txn_id = connection.execute("SELECT txn_id FROM transactions").fetchone()[0]
    connection.execute("DELETE FROM scores")

    with pytest.raises(psycopg.errors.CheckViolation):
        connection.execute(
            "INSERT INTO scores (txn_id, score, band, reason_codes, model_version, features) "
            "VALUES (%s, 0.5, 'none', '{}', 'x', '{}')",
            (txn_id,),
        )
    connection.rollback()


def test_worker_role_can_add_scores_but_not_change_them(app_connection, connection, database, broker):
    """The worker's role may insert scores and alerts; it may not rewrite or delete them.

    ワーカーの役割は、スコアとアラートを足せる。書き換えることも、消すこともできない。
    """
    work(database, broker, limit=50)

    for statement in ("UPDATE scores SET score = 0", "DELETE FROM alerts", "DELETE FROM scores"):
        with pytest.raises(psycopg.errors.InsufficientPrivilege):
            app_connection.execute(statement)
        app_connection.rollback()


def test_declines_are_loaded_from_the_gateway_log(connection, broker):
    """The decline history comes from the protected log table, keyed by tokens.

    拒否の履歴は、保護したログの表から読み込む。キーはトークン。
    """
    declined = connection.execute(
        "SELECT device_token, subnet_token, occurred_at FROM log_events "
        "WHERE event = 'payment_declined' LIMIT 1"
    ).fetchone()
    declines = load_declines(connection)
    at = declined[2].timestamp()

    assert declines.count(declined[0], declined[1], at - 1, at + 1)[0] >= 1
    assert declines.count(declined[0], declined[1], at + 1, at + 2) == (0, 0)
    assert isinstance(FeatureState(declines), FeatureState)


def test_worker_gives_out_the_same_counts_as_its_report_and_a_wait_for_every_event(
    connection, database, broker
):
    """What Prometheus collects from a run equals what the run reports: stored, duplicates, alerts.

    The second run sees the same events again, so every one of them is a duplicate.

    Prometheus が1回の実行から集めるものは、その実行の報告と同じ: 保存、重複、alert。

    2回目の実行は、同じイベントをもう一度見る。だから、全部が重複になる。
    """
    from riskcopilot.monitoring import metrics

    def now(name, **labels):
        """The current value of one series. / 系列1つの、いまの値。"""
        return metrics.REGISTRY.get_sample_value(name, labels) or 0

    def numbers():
        """Stored, duplicates, alerts, waits and commits so far.

        ここまでの保存・重複・alert・待ち・確定。
        """
        return (
            now("riskcopilot_worker_events_total", outcome="stored"),
            now("riskcopilot_worker_events_total", outcome="duplicate"),
            now("riskcopilot_worker_alerts_total"),
            now("riskcopilot_worker_event_to_commit_seconds_count"),
            now("riskcopilot_worker_commits_total"),
        )

    start = numbers()
    first = work(database, broker, metrics=metrics.WorkerMetrics())
    middle = numbers()
    broker.committed.clear()
    second = work(database, broker, metrics=metrics.WorkerMetrics())
    end = numbers()

    assert first.stored > 100 and first.alerts > 0 and first.duplicates == 0
    assert [b - a for a, b in zip(start, middle, strict=True)][:4] == [
        first.stored, 0, first.alerts, first.received,
    ]  # fmt: skip
    assert middle[4] - start[4] >= first.received / 200
    assert (second.stored, second.duplicates) == (0, first.received)
    assert [b - a for a, b in zip(middle, end, strict=True)][:4] == [0, second.duplicates, 0, second.received]
