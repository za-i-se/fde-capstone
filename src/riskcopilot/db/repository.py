"""Write the common models to their tables, idempotently.

Each model goes to one table whose primary key is the source's own identifier. Writing the same
record again changes nothing and is reported as a duplicate. A dispute is the one exception: when
a network sends a known dispute again with a new status, the status is updated (policy POL-002).

共通の型を、それぞれの表に、冪等に書く。

型ごとに表が1つあり、その主キーはソース自身の ID。同じレコードをもう一度書いても何も変わらず、
「重複」として報告される。例外は異議だけ: ネットワークが、すでにある異議を新しい状態で送り直して
きたときは、状態を更新する（ポリシー POL-002）。
"""

import re
from typing import Literal

import psycopg
from psycopg import sql

from riskcopilot.models import Dispute, Document, LogEvent, Merchant, Model, ReasonCode, TransactionEvent

Outcome = Literal["inserted", "updated", "duplicate"]
# The table of each model and the columns of its primary key.
# 型ごとの表と、その主キーの列。
TABLES: dict[type[Model], tuple[str, tuple[str, ...]]] = {
    TransactionEvent: ("transactions", ("txn_id",)),
    Dispute: ("disputes", ("dispute_id",)),
    LogEvent: ("log_events", ("event_id",)),
    Document: ("documents", ("doc_id",)),
    Merchant: ("merchants", ("merchant_id",)),
    ReasonCode: ("reason_codes", ("network", "reason_code")),
}
# What a later delivery of the same record may change. A dispute: its status (a later notification
# from the network). A policy: its title, text and date (a new version of the policy replaces the
# old one). Everything else is written once: evidence and complaints are never overwritten.
# 同じレコードがあとでもう一度届いたときに、変えてよいもの。異議: 状態（ネットワークからの、あとの通知）。
# ポリシー: 題名、本文、日付（新しい版が、古い版に置き換わる）。それ以外は、一度だけ書く:
# 証拠と苦情は、決して上書きしない。
UPDATES: dict[type[Model], tuple[str, ...]] = {
    Dispute: ("status", "responded_at"),
    Document: ("subject", "body", "received_at"),
}


# The IDs of ours that a complaint can name: a transaction or a dispute (see migration 0023).
# 苦情が名指しできる、こちらの ID: 取引か異議（migration 0023 を参照）。
COMPLAINT_REFERENCE = re.compile(r"\b(T-\d+|CB-\d+)\b")


def store(connection: psycopg.Connection, model: Model) -> Outcome:
    """Write one model to its table and say what happened.

    In: a connection (the caller owns the transaction) and a common model.
    Out: "inserted", "duplicate" (the row was already there, nothing changed) or "updated": a
    dispute whose status changed, or a policy whose text changed.

    型1つを、その表に書き、何が起きたかを返す。

    入力: 接続（トランザクションは呼び出し側が管理する）と、共通の型。
    出力: "inserted"、"duplicate"（行はすでにあり、何も変わらなかった）、"updated"（状態が変わった異議、
    または本文が変わったポリシー）。
    """
    table, key = TABLES[type(model)]
    row = model.model_dump()
    columns = list(row)
    statement = sql.SQL("INSERT INTO {} ({}) VALUES ({}) ON CONFLICT ({}) ").format(
        sql.Identifier(table),
        sql.SQL(", ").join(map(sql.Identifier, columns)),
        sql.SQL(", ").join(sql.Placeholder() * len(columns)),
        sql.SQL(", ").join(map(sql.Identifier, key)),
    )
    replaceable = UPDATES.get(type(model), ())
    if not replaceable or (isinstance(model, Document) and model.kind != "policy"):
        cursor = connection.execute(statement + sql.SQL("DO NOTHING"), list(row.values()))
        if cursor.rowcount == 1 and isinstance(model, Document) and model.kind == "complaint":
            # The transactions and disputes the complaint names, for the link to its disputes.
            # 苦情が名指しする取引と異議。異議との結び付きのため。
            for reference in sorted(set(COMPLAINT_REFERENCE.findall(model.body))):
                connection.execute(
                    "INSERT INTO complaint_references (doc_id, reference) VALUES (%s, %s) "
                    "ON CONFLICT DO NOTHING",
                    (model.doc_id, reference),
                )
        return "inserted" if cursor.rowcount == 1 else "duplicate"
    # `xmax = 0` is true for a row this statement inserted and false for one it updated.
    # `xmax = 0` は、この文が挿入した行では真、更新した行では偽になる。
    changed = sql.SQL(" OR ").join(
        sql.SQL("{t}.{c} IS DISTINCT FROM EXCLUDED.{c}").format(t=sql.Identifier(table), c=sql.Identifier(c))
        for c in replaceable
    )
    assignments = sql.SQL(", ").join(
        sql.SQL("{c} = EXCLUDED.{c}").format(c=sql.Identifier(c)) for c in replaceable
    )
    upsert = statement + sql.SQL("DO UPDATE SET {} WHERE {} RETURNING (xmax = 0)").format(
        assignments, changed
    )
    returned = connection.execute(upsert, list(row.values())).fetchone()
    if returned is None:
        return "duplicate"
    return "inserted" if returned[0] else "updated"
