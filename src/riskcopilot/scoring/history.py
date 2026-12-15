"""Database access for scoring: rebuild the feature history, and store scores and alerts.

The feature history lives in the worker's memory. When a worker starts, it reads the transactions
already stored, in time order, and passes them through `FeatureState.observe`; it also loads the
declined payments from the gateway log. After that its memory equals that of a worker that never
stopped, so a transaction gets the same score whether or not there was a restart before it.

採点のためのデータベースへのアクセス: 特徴量の履歴を作り直すことと、スコアとアラートを保存すること。

特徴量の履歴は、ワーカーのメモリにある。ワーカーは起動のとき、すでに保存されている取引を時刻の順に
読み、`FeatureState.observe` に通す。ゲートウェイのログから、拒否された支払いも読み込む。
そのあとは、一度も止まらなかったワーカーと同じ記憶になる。だから取引は、その前に再起動があっても
なくても、同じスコアになる。
"""

import functools
from collections.abc import Iterator

import psycopg
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb

from riskcopilot.correlation.cases import add_alert_to_case
from riskcopilot.models import TransactionEvent
from riskcopilot.release.manifest import rules_version
from riskcopilot.scoring.features import DeclineHistory, FeatureState
from riskcopilot.scoring.scorer import Score

_COLUMNS = ", ".join(TransactionEvent.model_fields)


def load_declines(connection: psycopg.Connection) -> DeclineHistory:
    """The declined payments in the gateway log, by device and subnet token.

    ゲートウェイのログにある拒否された支払いを、端末とサブネットのトークンごとに読み込む。
    """
    declines = DeclineHistory()
    rows = connection.execute(
        "SELECT occurred_at, device_token, subnet_token FROM log_events WHERE event = 'payment_declined'"
    )
    for occurred_at, device, subnet in rows:
        declines.add(occurred_at.timestamp(), device, subnet)
    return declines


def stored_transactions(connection: psycopg.Connection) -> Iterator[TransactionEvent]:
    """Every stored transaction as an event, in time order (ties broken by ID).

    The rows were validated when they were stored, so the events are built without validating again.

    保存されている取引すべてを、イベントとして、時刻の順に返す（同じ時刻なら ID の順）。

    行は保存のときに検証済みなので、イベントは検証し直さずに組み立てる。
    """
    query = f"SELECT {_COLUMNS} FROM transactions ORDER BY occurred_at, txn_id"  # noqa: S608 - fixed column names
    with connection.cursor(row_factory=dict_row) as cursor:
        for row in cursor.execute(query):
            yield TransactionEvent.model_construct(**row)


def rebuild_state(connection: psycopg.Connection) -> tuple[FeatureState, int]:
    """A feature state that has seen every stored transaction and decline. Out: (state, transactions seen).

    保存されている取引と拒否をすべて見たあとの、特徴量の履歴。出力:（履歴、見た取引の数）。
    """
    state = FeatureState(load_declines(connection))
    seen = 0
    for event in stored_transactions(connection):
        state.observe(event)
        seen += 1
    return state, seen


@functools.cache
def running_rules() -> str:
    """The name of the rules this process scores with (see `rules_version`), worked out once.

    このプロセスが採点に使うルールの名前（`rules_version` を参照）。1回だけ求める。
    """
    return rules_version()


def save_score(
    connection: psycopg.Connection, event: TransactionEvent, score: Score, rules: str | None = None
) -> int | None:
    """Store the score of a transaction and, if its band is not "none", an alert in the customer's case.

    The row says which model and which rules made the score (`rules`: this process's own rules
    unless given), so that what one release scored can be found later.

    The caller runs this in the same database transaction as the transaction row itself.
    Out: the ID of the case the alert went into, or None when there was no alert.

    取引のスコアを保存する。区分が "none" でなければ、アラートも保存し、その顧客のケースに入れる。

    行には、どのモデルとどのルールで採点したかを入れる（`rules`: 渡さなければ、このプロセス自身のルール）。
    あとで、あるリリースが採点したものを探せるようにするため。

    呼び出し側は、これを、取引の行そのものと同じデータベースのトランザクションの中で実行する。
    出力: アラートが入ったケースの ID。アラートがなければ None。
    """
    codes = list(score.reason_codes)
    connection.execute(
        "INSERT INTO scores "
        "(txn_id, score, band, reason_codes, model_score, model_version, rules_version, features) "
        "VALUES (%s, %s, %s, %s, %s, %s, %s, %s)",
        (
            event.txn_id,
            score.score,
            score.band,
            codes,
            score.model_score,
            score.model_version,
            rules or running_rules(),
            Jsonb(score.features),
        ),
    )
    if score.band != "none":
        case_id = add_alert_to_case(connection, event.customer_ref, event.occurred_at, score.score)
        connection.execute(
            "INSERT INTO alerts (txn_id, score, band, reason_codes, raised_at, case_id) "
            "VALUES (%s, %s, %s, %s, %s, %s)",
            (event.txn_id, score.score, score.band, codes, event.occurred_at, case_id),
        )
        return case_id
    return None
