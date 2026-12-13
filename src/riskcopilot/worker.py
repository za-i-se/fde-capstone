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
import time
from dataclasses import dataclass

import psycopg
from pydantic import ValidationError

from riskcopilot.config import get_settings
from riskcopilot.db.connection import app_conninfo
from riskcopilot.db.repository import store
from riskcopilot.log_safety import install_log_redaction
from riskcopilot.models import TransactionEvent
from riskcopilot.scoring.history import rebuild_state, save_score
from riskcopilot.scoring.model import LinearModel
from riskcopilot.scoring.scorer import Scorer
from riskcopilot.stream import TRANSACTIONS_DEAD_LETTERS, TRANSACTIONS_TOPIC, Consumer, Message, Producer

GROUP = "scoring-worker"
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
) -> WorkerReport:
    """Consume transaction events, score them and store them until stopped or idle.

    In: a consumer of the transactions topic, a producer for dead letters, an application-role
    connection, and how long to wait without a message before stopping (None: never stop).
    `batch` is how many messages share one database transaction and one offset commit.
    With a `scorer`, every new transaction is scored and its score (and alert) is stored together
    with it: a stored transaction always has a score. A transaction that was already stored is
    not scored again.
    Out: the counts of this run.

    取引のイベントを受け取って保存する。止められるか、メッセージが来なくなるまで続ける。

    入力: 取引のトピックの consumer、dead-letter 用の producer、アプリ用の役割の接続、
    メッセージが来ないまま何秒待ったら止まるか（None なら止まらない）。
    `batch` は、1つのデータベースのトランザクションと1回の offset の確定にまとめるメッセージの数。
    `scorer` を渡すと、新しい取引をすべて採点し、スコア（とアラート）を取引と一緒に保存する:
    保存されている取引には、必ずスコアがある。すでに保存されていた取引は、採点し直さない。
    出力: この実行での件数。
    """
    report = WorkerReport()
    last: Message | None = None
    uncommitted = 0
    idle_since = time.monotonic()
    while True:
        message = consumer.poll(poll_seconds)
        if message is None:
            last, uncommitted = _commit(connection, consumer, dead_letters, last), 0
            if until_idle is not None and time.monotonic() - idle_since >= until_idle:
                return report
            continue
        idle_since = time.monotonic()
        report.received += 1
        try:
            event = TransactionEvent.model_validate_json(message.value)
            # A savepoint: if the database refuses this one row, the rows before it in the batch stay.
            # savepoint を使う: データベースがこの1行を拒否しても、同じまとまりの前の行は残る。
            score = scorer.score(event) if scorer else None
            with connection.transaction():
                outcome = store(connection, event)
                if score and outcome == "inserted":
                    save_score(connection, event, score)
        except (ValidationError, psycopg.DataError, psycopg.IntegrityError):
            dead_letters.publish(TRANSACTIONS_DEAD_LETTERS, message.key, message.value)
            report.dead_letters += 1
        else:
            if outcome == "inserted":
                report.stored += 1
                if scorer and score:
                    # Only now does the transaction become part of the history for later ones.
                    # ここで初めて、この取引が、あとの取引のための履歴の一部になる。
                    scorer.observe(event)
                    report.alerts += score.band != "none"
            else:
                report.duplicates += 1
        last = message
        uncommitted += 1
        if uncommitted >= batch:
            last, uncommitted = _commit(connection, consumer, dead_letters, last), 0


def _commit(
    connection: psycopg.Connection, consumer: Consumer, dead_letters: Producer, last: Message | None
) -> None:
    """Commit the database first, then the dead letters, then the stream offset.

    Returns None, the new value of "last uncommitted message".

    先にデータベースを確定し、次に dead-letter、最後にストリームの offset を確定する。

    None を返す（「まだ確定していない最後のメッセージ」の新しい値）。
    """
    if last is not None:
        connection.commit()
        dead_letters.flush()
        consumer.commit(last)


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
    settings = get_settings()
    ensure_topics(settings.kafka_bootstrap, [TRANSACTIONS_TOPIC, TRANSACTIONS_DEAD_LETTERS])
    consumer = KafkaConsumer(settings.kafka_bootstrap, TRANSACTIONS_TOPIC, GROUP)
    try:
        with psycopg.connect(app_conninfo(settings)) as connection:
            # Rebuild the feature history from what is already stored, so that a restart does not
            # change any later score.
            # すでに保存されているものから特徴量の履歴を作り直す。再起動しても、あとのスコアが変わらない。
            state, seen = rebuild_state(connection)
            connection.rollback()
            model = LinearModel.load()
            logger.info("model %s; history rebuilt from %d stored transactions", model.version, seen)
            report = run(
                consumer,
                KafkaProducer(settings.kafka_bootstrap),
                connection,
                args.until_idle,
                scorer=Scorer(model, state),
            )
    finally:
        consumer.close()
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
