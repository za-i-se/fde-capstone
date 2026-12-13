"""Reading as a given person: disputes, transactions and search results, each within that person's scope.

Staff with the reading permission see everything of that kind. A merchant user sees the disputes
and transactions of their own merchant and nothing else. Changing the ID in a request to another
merchant's record is refused and recorded (the attack is known as IDOR), with the same answer
whether the record exists or not, so that the answer does not reveal which IDs exist.

Search takes its audiences from the person's roles. The caller cannot pass them.

Rows returned here hold protected data only: tokens, masks, IDs and amounts.

ある人として読む: 異議、取引、検索結果。どれも、その人の範囲の中で。

読む権限のある社員は、その種類のものをすべて見られる。加盟店ユーザーが見られるのは、自分の加盟店の異議と
取引だけ。依頼の中の ID を、他の加盟店の記録のものに書き換えても、断られて記録される（IDOR と呼ばれる攻撃）。
その記録が存在してもしなくても、答えは同じ。答えから、どの ID が存在するかが分からないようにするため。

検索の「見てよい範囲」は、その人の役割から決まる。呼ぶ側は、それを渡せない。

ここで返す行に入っているのは、保護したデータだけ: トークン、マスク、ID、金額。
"""

import psycopg
from psycopg.rows import dict_row

from riskcopilot.access.control import Access, Actor
from riskcopilot.access.roles import (
    READ_DISPUTES,
    READ_OWN_MERCHANT,
    READ_TRANSACTIONS,
    SEARCH,
    audiences_for,
)
from riskcopilot.retrieval.search import Retriever, SearchResult

NOT_VISIBLE = "This record does not exist or is not visible to you."
_DISPUTE = (
    "SELECT dispute_id, network, txn_id, reason_code, reason_text, amount, currency, merchant_id, "
    "received_at, due_at, status FROM disputes"
)
_TRANSACTION = (
    "SELECT txn_id, occurred_at, amount, currency, payment_method, txn_kind, refund_of, merchant_id, "
    "customer_ref, card_bin, card_last4, channel FROM transactions"
)


def _reader(
    connection: psycopg.Connection, access: Access, user_id: str, permission: str, resource: str
) -> tuple[Actor, str | None]:
    """Who is reading, and the merchant they are limited to (None: no limit). Refuses anyone else.

    誰が読んでいるかと、その人が限定されている加盟店（None なら、限定なし）。それ以外の人は断る。
    """
    actor = access.actor(connection, user_id)
    if actor.may(permission):
        return actor, None
    if actor.may(READ_OWN_MERCHANT) and actor.merchant_id:
        return actor, actor.merchant_id
    access.deny(connection, user_id, permission, resource, "The role required for this is missing.")
    raise AssertionError("unreachable")  # pragma: no cover


def _one(
    connection: psycopg.Connection,
    access: Access,
    user_id: str,
    permission: str,
    query: str,
    kind: str,
    key: str,
) -> dict | None:
    """Read one record by ID within the reader's scope. / 読む人の範囲の中で、記録を1件、ID で読む。"""
    resource = f"{kind}:{key}"
    _, scope = _reader(connection, access, user_id, permission, resource)
    with connection.cursor(row_factory=dict_row) as cursor:
        row = cursor.execute(query, (key,)).fetchone()
    if scope is not None and (row is None or row["merchant_id"] != scope):
        access.deny(connection, user_id, permission, resource, NOT_VISIBLE, exists=row is not None)
    return row


def get_dispute(connection: psycopg.Connection, access: Access, user_id: str, dispute_id: str) -> dict | None:
    """One dispute as this person may see it. None for staff when it does not exist.

    その人が見てよい形での、異議1件。社員に対しては、存在しなければ None。
    """
    return _one(
        connection, access, user_id, READ_DISPUTES, f"{_DISPUTE} WHERE dispute_id = %s", "dispute", dispute_id
    )


def get_transaction(connection: psycopg.Connection, access: Access, user_id: str, txn_id: str) -> dict | None:
    """One transaction as this person may see it. None for staff when it does not exist.

    その人が見てよい形での、取引1件。社員に対しては、存在しなければ None。
    """
    query = f"{_TRANSACTION} WHERE txn_id = %s"  # noqa: S608 - the query text is a constant of this module
    return _one(connection, access, user_id, READ_TRANSACTIONS, query, "transaction", txn_id)


def _many(
    connection: psycopg.Connection,
    access: Access,
    user_id: str,
    permission: str,
    query: str,
    merchant_id: str | None,
    limit: int,
) -> list[dict]:
    """List records, of one merchant or (staff only) of all.

    記録の一覧。加盟店1つ分か、（社員だけ）全部。
    """
    resource = f"merchant:{merchant_id or '*'}"
    _, scope = _reader(connection, access, user_id, permission, resource)
    if scope is not None and merchant_id not in (None, scope):
        access.deny(connection, user_id, permission, resource, NOT_VISIBLE)
    merchant_id = scope or merchant_id
    with connection.cursor(row_factory=dict_row) as cursor:
        return cursor.execute(query, {"merchant_id": merchant_id, "limit": limit}).fetchall()


def list_disputes(
    connection: psycopg.Connection,
    access: Access,
    user_id: str,
    merchant_id: str | None = None,
    limit: int = 50,
) -> list[dict]:
    """Disputes this person may see, nearest deadline first. A merchant user gets their own merchant's.

    その人が見てよい異議の一覧。期限の近い順。加盟店ユーザーには、自分の加盟店のものを返す。
    """
    query = (
        f"{_DISPUTE} WHERE (%(merchant_id)s::text IS NULL OR merchant_id = %(merchant_id)s) "  # noqa: S608
        "ORDER BY due_at, dispute_id LIMIT %(limit)s"
    )
    return _many(connection, access, user_id, READ_DISPUTES, query, merchant_id, limit)


def list_transactions(
    connection: psycopg.Connection,
    access: Access,
    user_id: str,
    merchant_id: str | None = None,
    limit: int = 50,
) -> list[dict]:
    """Transactions this person may see, newest first. A merchant user gets their own merchant's.

    その人が見てよい取引の一覧。新しい順。加盟店ユーザーには、自分の加盟店のものを返す。
    """
    query = (
        f"{_TRANSACTION} WHERE (%(merchant_id)s::text IS NULL OR merchant_id = %(merchant_id)s) "  # noqa: S608
        "ORDER BY occurred_at DESC, txn_id LIMIT %(limit)s"
    )
    return _many(connection, access, user_id, READ_TRANSACTIONS, query, merchant_id, limit)


def search(
    connection: psycopg.Connection,
    access: Access,
    user_id: str,
    retriever: Retriever,
    question: str,
    **filters,
) -> SearchResult:
    """Search as this person. What may be shown follows from their roles and cannot be widened by the caller.

    Example: a support agent's search never returns an investigation note, as a hit, a similar
    case or a citation, because the note's audience is not among the agent's.

    その人として検索する。見せてよい範囲は役割から決まり、呼ぶ側が広げることはできない。
    """
    actor = access.require(connection, user_id, SEARCH, "search")
    filters.pop("audiences", None)
    return retriever.search(connection, question, audiences=audiences_for(actor.roles), **filters)
