"""The worker: takes protected transaction events from the stream and stores them.

    uv run python -m riskcopilot.worker                 # run until stopped
    uv run python -m riskcopilot.worker --until-idle 5  # stop after 5 seconds without a message

For every message the worker checks that it is a valid transaction event and writes it with
`INSERT ... ON CONFLICT DO NOTHING`. The order of the two commits is what makes it safe:

  1. the database transaction is committed;
  2. only then is the stream offset committed.

If the worker dies between the two, the broker delivers the same messages again after the restart,
and the primary key turns them into no-ops. An event is therefore never lost and never stored
twice (NFR-16, NFR-17, RES-06).

A message that is not a valid event is not dropped and does not block the stream: it is published
to a dead-letter topic and counted.

The worker connects as the application role. It has no access to the vault, holds no key and never
sees a clear value; it does not import the protection code that loads a language model.
Each new transaction is scored in this loop (scoring/), from tokens and numbers only.

ワーカー: 保護した取引のイベントをストリームから受け取り、保存する。

メッセージごとに、正しい取引のイベントかを確かめ、`INSERT ... ON CONFLICT DO NOTHING` で書く。
安全なのは、2つの確定の順番のおかげ:

  1. データベースのトランザクションを確定する
  2. そのあとでだけ、ストリームの offset を確定する

その間でワーカーが落ちると、再起動のあと、ブローカーは同じメッセージをもう一度届ける。
主キーがあるので、それは何も起こさない。だから、イベントは失われず、2回保存されることもない
（NFR-16、NFR-17、RES-06）。

正しいイベントでないメッセージは、捨てないし、ストリームを止めもしない。
dead-letter のトピックに出して、数える。

ワーカーは、アプリ用の役割でつなぐ。保管庫に触れず、鍵を持たず、平文の値を見ることがない。
言語モデルを読み込む保護のコードを import しない。新しい取引は、このループの中で採点する（scoring/）。
使うのは、トークンと数字だけ。
"""

import argparse
import logging
import signal
import time
from collections.abc import Callable
from dataclasses import dataclass

import psycopg
from pydantic import ValidationError

from riskcopilot import tracing
from riskcopilot.config import get_settings
from riskcopilot.correlation.store import correlate
from riskcopilot.db.connection import app_conninfo
from riskcopilot.db.repository import store
from riskcopilot.log_safety import install_log_redaction
from riskcopilot.models import TransactionEvent
from riskcopilot.monitoring import metrics as process_metrics
from riskcopilot.monitoring.metrics import WorkerMetrics
from riskcopilot.release.manifest import check_at_startup
from riskcopilot.scoring.history import rebuild_state, running_rules, save_score
from riskcopilot.scoring.model import LinearModel
from riskcopilot.scoring.scorer import Scorer
from riskcopilot.stream import TRANSACTIONS_DEAD_LETTERS, Consumer, Message, Producer

GROUP = "scoring-worker"
# The longest a handled transaction waits for its commit while others keep arriving. Measured in
# the load test (docs/evidence/load-test.json): without a limit, a transaction at 290 a second
# waited 0.9 seconds at the median for a batch of 500 to fill.
# 処理した取引が、ほかの取引が届き続けるあいだに確定を待つ、最長の時間。負荷テストで測った
# （docs/evidence/load-test.json）: 上限がないと、1秒 290 件のとき、取引は 500 件のまとまりが埋まるのを、
# 中央値で 0.9 秒待った。
MAX_WAIT = 0.02
# How many idle seconds pass before the worker asks the database a one-word question. In staging
# the connection of a worker that waited 14 minutes for its first event was gone when the event
# came: the worker ended, and the event waited 45 seconds for the next one (ADR 0043). Well below
# the four minutes after which Azure drops a connection nothing travels on.
# 何も来ないまま何秒たったら、ワーカーがデータベースにひとこと尋ねるか。staging で、最初のイベントを
# 14 分待ったワーカーの接続は、イベントが来たときには切れていた: ワーカーは終わり、イベントは次の
# ワーカーを 45 秒待った（ADR 0043）。何も流れない接続を Azure が切る 4 分より、十分に短い。
PING_EVERY = 30.0
logger = logging.getLogger("riskcopilot.worker")


@dataclass
class WorkerReport:
    """What one run of the worker did.

    ワーカーの1回の実行で起きたこと。
    """

    received: int = 0
    stored: int = 0
    duplicates: int = 0
    dead_letters: int = 0
    alerts: int = 0


def run(
    consumer: Consumer,
    dead_letters: Producer,
    connection: psycopg.Connection,
    until_idle: float | None = None,
    batch: int = 500,
    poll_seconds: float = 1.0,
    scorer: Scorer | None = None,
    after_alerts: Callable[[psycopg.Connection], object] | None = None,
    correlate_every: float = 30.0,
    on_commit: Callable[[list[Message]], object] | None = None,
    max_wait: float | None = MAX_WAIT,
    dead_letter_topic: str = TRANSACTIONS_DEAD_LETTERS,
    metrics: WorkerMetrics | None = None,
    ping_every: float | None = PING_EVERY,
) -> WorkerReport:
    """Consume transaction events, score them and store them until stopped or idle.

    In: a consumer of the transactions topic, a producer for dead letters, an application-role
    connection, and how long to wait without a message before stopping (None: never stop).
    `batch` is how many messages share one database transaction and one offset commit at most,
    and `max_wait` is how many seconds the first of them waits for the commit at most: without it,
    a stream slower than `batch` messages a second makes every transaction wait for the batch to
    fill, although the worker has nothing to do (None: wait for the batch or for silence).
    With a `scorer`, every new transaction is scored and its score (and alert) is stored together
    with it: a stored transaction always has a score. A transaction that was already stored is
    not scored again.
    `after_alerts` is called after a commit that stored new alerts (ring detection), at most once
    every `correlate_every` seconds while messages keep coming, and once more when the stream
    falls idle, so that the rings are up to date soon after the alerts.
    `on_commit` is called after every commit with the messages that the commit covered (the load
    test measures from it how long a transaction waited for its score to be stored).

    `metrics` is told about every event and every commit, for Prometheus to collect.
    `ping_every` is how many idle seconds pass before the worker asks the database a one-word
    question (None: never). A network between the worker and the database may drop a connection
    nothing was said on; the next event then found a dead connection (staging, 2026-12-16; ADR 0043).
    Out: the counts of this run.

    取引のイベントを受け取って保存する。止められるか、メッセージが来なくなるまで続ける。

    入力: 取引のトピックの consumer、dead-letter 用の producer、アプリ用の役割の接続、
    メッセージが来ないまま何秒待ったら止まるか（None なら止まらない）。
    `batch` は、1つのデータベースのトランザクションと1回の offset の確定にまとめるメッセージの数の上限。
    `max_wait` は、そのうち最初の1件が確定を待つ秒数の上限: これがないと、1秒に `batch` 件より遅い
    ストリームでは、ワーカーが暇でも、どの取引もまとまりが埋まるのを待つことになる（None なら、まとまりが
    埋まるか、静かになるまで待つ）。
    `scorer` を渡すと、新しい取引をすべて採点し、スコア（とアラート）を取引と一緒に保存する:
    保存されている取引には、必ずスコアがある。すでに保存されていた取引は、採点し直さない。
    `after_alerts` は、新しいアラートを保存した確定のあとに呼ぶ（不正グループの検出）。メッセージが
    続いているあいだは `correlate_every` 秒に多くても1回、ストリームが静かになったらもう1回呼ぶ。
    アラートのすぐあとに、グループが最新になる。
    `on_commit` は、確定のたびに、その確定に含まれたメッセージを渡して呼ぶ（負荷テストが、取引のスコアが
    保存されるまでの待ち時間を、ここから測る）。

    `metrics` には、イベントと確定のたびに知らせる。Prometheus が集めるため。
    `ping_every` は、何も来ないまま何秒たったら、データベースにひとこと尋ねるか（None なら尋ねない）。
    ワーカーとデータベースのあいだのネットワークは、何も流れていない接続を切ることがある。そうなると、
    次のイベントは、切れた接続に当たる（staging、2026-12-16。ADR 0043）。
    出力: この実行での件数。
    """
    report = WorkerReport()
    new_alerts = False
    correlated_at = float("-inf")

    def commit(idle: bool) -> None:
        """Commit the batch; then, if alerts were stored and it is time, run `after_alerts` and commit.

        まとまりを確定する。そのあと、アラートが保存されていて、時間になっていれば、
        `after_alerts` を実行して確定する。
        """
        nonlocal last, uncommitted, new_alerts, correlated_at
        _commit(connection, consumer, dead_letters, last)
        last, uncommitted = None, 0
        if covered:
            if metrics:
                metrics.committed(covered)
            if on_commit:
                on_commit(covered[:])
            covered.clear()
        due = idle or time.monotonic() - correlated_at >= correlate_every
        if after_alerts and new_alerts and due:
            with tracing.span("worker.correlate"):
                after_alerts(connection)
                connection.commit()
            new_alerts, correlated_at = False, time.monotonic()

    last: Message | None = None
    uncommitted = 0
    covered: list[Message] = []
    idle_since = spoke_at = time.monotonic()
    first_at = 0.0
    while True:
        # With messages waiting for their commit, wait for the next one only as long as the oldest may wait.
        # 確定を待つメッセージがあるときは、いちばん古い1件が待てる時間だけ、次のメッセージを待つ。
        timeout = poll_seconds
        if uncommitted and max_wait is not None:
            timeout = max(0.0, min(poll_seconds, first_at + max_wait - time.monotonic()))
        message = consumer.poll(timeout)
        if message is None:
            if timeout < poll_seconds:
                # The wait was cut short for the commit: the stream is not known to be idle yet.
                # 確定のために待ちを切り上げた: ストリームが静かになったとは、まだ言えない。
                commit(idle=False)
                continue
            commit(idle=True)
            if until_idle is not None and time.monotonic() - idle_since >= until_idle:
                return report
            if ping_every is not None and time.monotonic() - max(idle_since, spoke_at) >= ping_every:
                # Something travels on the connection, so nothing between here and the database
                # takes it for abandoned. A connection that is already gone is found now, while
                # no event waits, and not by the next event.
                # 接続の上を何かが流れるので、ここからデータベースまでのあいだの何ものも、放置された
                # 接続だと見なさない。すでに切れている接続は、イベントが待っていない今、見つかる。
                connection.execute("SELECT 1")
                connection.commit()
                spoke_at = time.monotonic()
            continue
        idle_since = time.monotonic()
        if not uncommitted:
            first_at = idle_since
        report.received += 1
        received_at = scored_at = time.time_ns()
        case_id = None
        try:
            event = TransactionEvent.model_validate_json(message.value)
            # A savepoint: if the database refuses this one row, the rows before it in the batch stay.
            # savepoint を使う: データベースがこの1行を拒否しても、同じまとまりの前の行は残る。
            score = scorer.score(event) if scorer else None
            scored_at = time.time_ns()
            with connection.transaction():
                outcome = store(connection, event)
                if score and outcome == "inserted":
                    case_id = save_score(connection, event, score)
        except (ValidationError, psycopg.DataError, psycopg.IntegrityError):
            dead_letters.publish(dead_letter_topic, message.key, message.value)
            report.dead_letters += 1
            if metrics:
                metrics.event("dead_letter")
        else:
            if outcome == "inserted":
                report.stored += 1
                if scorer and score:
                    # Only now does the transaction become part of the history for later ones.
                    # ここで初めて、この取引が、あとの取引のための履歴の一部になる。
                    scorer.observe(event)
                    report.alerts += score.band != "none"
                    new_alerts = new_alerts or score.band != "none"
            else:
                report.duplicates += 1
            if metrics:
                alerted = bool(score) and outcome == "inserted" and score.band != "none"
                metrics.event("stored" if outcome == "inserted" else "duplicate", alerted)
            _trace(message, event, score, outcome, received_at, scored_at, case_id)
        last = message
        uncommitted += 1
        if on_commit or metrics:
            covered.append(message)
        if uncommitted >= batch or (max_wait is not None and time.monotonic() - first_at >= max_wait):
            commit(idle=False)


def _trace(
    message: Message,
    event: TransactionEvent,
    score,
    outcome: str,
    received_at: int,
    scored_at: int,
    case_id: int | None = None,
) -> None:
    """Trace one handled transaction, if it was picked at ingestion or raised an alert.

    The spans are made after the work, from the times that were measured, so that a transaction
    that is not traced costs two readings of the clock and nothing else. A transaction that was
    picked at ingestion continues that trace (its ID came in the message headers); an alert on
    a transaction that was not picked starts a trace of its own.

    処理した取引を1件、トレースする。取り込みで選ばれたか、アラートが出た場合だけ。
    スパンは、仕事のあとで、測っておいた時刻から作る。だから、追わない取引にかかるのは、時計を2回読む分だけ。
    取り込みで選ばれた取引は、そのトレースを続ける（ID が、メッセージのヘッダーで届いている）。
    選ばれなかった取引でアラートが出たときは、そこから新しいトレースを始める。

    The ID of the case the alert went into is on the span, so what people did about that case
    later (their own traces, hours or days apart) can be found from the transaction's trace.

    アラートが入ったケースの ID を、スパンに載せる。あとで人がそのケースについて行ったこと
    （何時間も何日もあとの、別のトレース）を、取引のトレースから探せるようにするため。
    """
    if not tracing.active():
        return
    carried = dict(message.headers)
    alerted = score is not None and score.band != "none" and outcome == "inserted"
    if "traceparent" not in carried and not alerted:
        return
    done_at = time.time_ns()
    whole = tracing.record(
        "worker.transaction", received_at, done_at, carried or None,
        txn__id=event.txn_id, txn__outcome=outcome, alert__raised=alerted, stream__topic=message.topic,
        case__id=case_id,
    )  # fmt: skip
    if score is not None:
        tracing.record(
            "worker.score", received_at, scored_at, whole,
            score__value=round(score.score, 4), score__band=score.band,
            score__reasons=list(score.reason_codes), model__version=score.model_version,
        )  # fmt: skip
    tracing.record(
        "worker.store", scored_at, done_at, whole,
        txn__outcome=outcome, alert__raised=alerted, case__id=case_id,
    )  # fmt: skip


def _commit(
    connection: psycopg.Connection, consumer: Consumer, dead_letters: Producer, last: Message | None
) -> None:
    """Commit the database first, then the dead letters, then the stream offset.


    先にデータベースを確定し、次に dead-letter、最後にストリームの offset を確定する。
    """
    if last is not None:
        connection.commit()
        dead_letters.flush()
        consumer.commit(last)


def stop_cleanly(signal_number: int, frame: object) -> None:
    """Turn a request to terminate into an ordinary exit, so that the worker's clean-up runs.

    A worker that is terminated without this dies with its consumer still a member of the group.
    The broker then waits for it (45 seconds, measured in the bad-release drill) before it hands
    the partition to the next worker, and nothing is scored in that time. With an ordinary exit
    the consumer is closed, leaves the group, and the next worker reads at once.

    終了の要求を、ふつうの終了に変える。ワーカーの後片づけが動くようにするため。

    これなしで終了させられたワーカーは、consumer がグループの一員のまま死ぬ。ブローカーは、それを待ってから
    （45 秒。悪いリリースの訓練で測った）次のワーカーに partition を渡すので、そのあいだは何も採点されない。
    ふつうに終了すれば、consumer は閉じられてグループを抜け、次のワーカーがすぐに読める。
    """
    raise SystemExit(0)


def main() -> None:
    """Command-line entry point: connect as the application role and run the worker on the broker.

    コマンドラインの入口: アプリ用の役割でつなぎ、ブローカーに対してワーカーを動かす。
    """
    from riskcopilot.stream.kafka import KafkaConsumer, KafkaProducer, ensure_topics

    parser = argparse.ArgumentParser(description="Store transaction events from the event stream.")
    parser.add_argument("--until-idle", type=float, default=None, help="stop after this many idle seconds")
    args = parser.parse_args()
    install_log_redaction()
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    signal.signal(signal.SIGTERM, stop_cleanly)
    settings = get_settings()
    # A worker that is not the release it was deployed as does not score anything.
    # 配布されたリリースと違うワーカーは、何も採点しない。
    released = check_at_startup(settings, scoring_only=True)
    if released:
        logger.info("release %s", released.get("commit", "unknown"))
    tracing.configure(settings, "worker")
    # The worker's own numbers, for Prometheus; without METRICS_PORT nothing is served or counted.
    # worker 自身の数字。Prometheus 向け。METRICS_PORT がなければ、出さないし、数えない。
    served = process_metrics.serve(settings.metrics_port, settings.metrics_host)
    topic, set_aside = settings.transactions_topic, f"{settings.transactions_topic}.dead-letters"
    ensure_topics(settings.kafka_bootstrap, [topic, set_aside])
    consumer = KafkaConsumer(settings.kafka_bootstrap, topic, GROUP)
    try:
        with psycopg.connect(app_conninfo(settings)) as connection:
            # Rebuild the feature history from what is already stored, so that a restart does not
            # change any later score.
            # すでに保存されているものから特徴量の履歴を作り直す。再起動しても、あとのスコアが変わらない。
            state, seen = rebuild_state(connection)
            connection.rollback()
            model = LinearModel.load()
            process_metrics.running(
                "worker", model.version, running_rules(), (released or {}).get("commit", "")
            )
            logger.info("model %s; history rebuilt from %d stored transactions", model.version, seen)
            report = run(
                consumer,
                KafkaProducer(settings.kafka_bootstrap),
                connection,
                args.until_idle,
                scorer=Scorer(model, state),
                after_alerts=correlate,
                dead_letter_topic=set_aside,
                metrics=WorkerMetrics() if served else None,
            )
    finally:
        consumer.close()
        tracing.shutdown()
    logger.info(
        "received %d  stored %d  duplicates %d  dead letters %d  alerts %d",
        report.received,
        report.stored,
        report.duplicates,
        report.dead_letters,
        report.alerts,
    )


if __name__ == "__main__":
    main()
