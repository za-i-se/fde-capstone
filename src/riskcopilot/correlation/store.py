"""Run ring detection on the stored data and write the result.

    uv run python -m riskcopilot.correlation        (also run by the worker after new alerts)

`correlate` reads the transactions and the declined payments, finds the rings and writes them:
the ring with its counts and summary, its links, members and transactions, and the ring of each
member's case. Running it again on the same data changes nothing; on more data a ring keeps its ID
and grows.

The status of a ring belongs to the analysts and is never overwritten here. A ring that has been
absorbed by another one is kept and marked as merged, so that a decision made on it is not lost.

保存されているデータで不正グループの検出を実行し、結果を書く。

`correlate` は、取引と拒否された支払いを読み、グループを見つけて書く: グループとその件数・要約、
つながり、メンバー、取引、そして各メンバーのケースが属するグループ。同じデータでもう一度実行しても、
何も変わらない。データが増えた場合、グループは ID を保ったまま大きくなる。

グループの状態はアナリストのもので、ここで上書きすることはない。ほかのグループに吸収されたグループは、
消さずに merged の印を付けて残す。そこに下された判断を失わないため。
"""

import psycopg
from psycopg.rows import class_row
from psycopg.types.json import Jsonb

from riskcopilot.correlation.rings import Ring, Txn, find_rings
from riskcopilot.correlation.summary import summarise

_TXN_COLUMNS = (
    "t.txn_id, t.occurred_at, t.customer_ref, t.merchant_id, t.txn_type, t.amount::float8 AS amount, "
    "t.card_bin, t.device_token, t.device_family_token, t.subnet_token, t.beneficiary_token, "
    "t.email_stem_token, t.phone_block_token, (a.txn_id IS NOT NULL) AS alerted"
)


def load(connection: psycopg.Connection) -> tuple[list[Txn], list[tuple]]:
    """The stored transactions (with whether each was alerted) and the declined payments.

    保存されている取引（アラートになったかどうかを含む）と、拒否された支払い。
    """
    with connection.cursor(row_factory=class_row(Txn)) as cursor:
        transactions = cursor.execute(
            f"SELECT {_TXN_COLUMNS} FROM transactions t LEFT JOIN alerts a USING (txn_id)"  # noqa: S608 - fixed columns
        ).fetchall()
    declines = connection.execute(
        "SELECT occurred_at, subnet_token FROM log_events WHERE event = 'payment_declined'"
    ).fetchall()
    return transactions, declines


def correlate(connection: psycopg.Connection) -> dict:
    """Detect the rings and store them. The caller commits.

    Out: {"rings": how many, "customers": in rings, "transactions": in rings, "ring_ids": [...]}.

    不正グループを検出して保存する。確定は呼び出し側が行う。

    出力: {"rings": グループの数, "customers": グループに入った顧客,
    "transactions": 同じく取引, "ring_ids": [...]}。
    """
    transactions, declines = load(connection)
    rings = find_rings(transactions, declines)
    by_id = {txn.txn_id: txn for txn in transactions}
    _mark_absorbed(connection, rings)
    connection.execute("DELETE FROM ring_links")
    connection.execute("DELETE FROM ring_members")
    connection.execute("DELETE FROM ring_transactions")
    for ring in rings:
        summary = summarise(ring, by_id)
        connection.execute(
            "INSERT INTO rings (ring_id, customers, transactions, alerts, merchants, "
            "first_seen, last_seen, summary) "
            "VALUES (%(ring_id)s, %(customers)s, %(transactions)s, %(alerts)s, %(merchants)s, "
            "%(first)s, %(last)s, %(summary)s) "
            "ON CONFLICT (ring_id) DO UPDATE SET customers = EXCLUDED.customers, "
            "transactions = EXCLUDED.transactions, alerts = EXCLUDED.alerts, "
            "merchants = EXCLUDED.merchants, "
            "first_seen = EXCLUDED.first_seen, last_seen = EXCLUDED.last_seen, summary = EXCLUDED.summary, "
            "updated_at = now() WHERE rings.summary IS DISTINCT FROM EXCLUDED.summary",
            {
                "ring_id": ring.ring_id,
                "customers": summary["customers"],
                "transactions": summary["transactions"],
                "alerts": summary["alerts"],
                "merchants": summary["merchants"],
                "first": summary["first_seen"],
                "last": summary["last_seen"],
                "summary": Jsonb(summary),
            },
        )
        with connection.cursor() as cursor:
            cursor.executemany(
                "INSERT INTO ring_links (ring_id, kind, token, customers, detail) "
                "VALUES (%s, %s, %s, %s, %s)",
                [(ring.ring_id, x.kind, x.token, len(x.customers), Jsonb(x.detail)) for x in ring.links],
            )
            cursor.executemany(
                "INSERT INTO ring_members (ring_id, customer_ref) VALUES (%s, %s)",
                [(ring.ring_id, customer) for customer in sorted(ring.customers)],
            )
            cursor.executemany(
                "INSERT INTO ring_transactions (ring_id, txn_id) VALUES (%s, %s)",
                [(ring.ring_id, txn_id) for txn_id in sorted(ring.txn_ids)],
            )
    # Each member's case points to its ring; a case whose customer is in no ring points to none.
    # 各メンバーのケースは、そのグループを指す。どのグループにも入っていない顧客のケースは、何も指さない。
    connection.execute(
        "UPDATE cases c SET ring_id = m.ring_id FROM ring_members m "
        "WHERE m.customer_ref = c.customer_ref AND c.ring_id IS DISTINCT FROM m.ring_id"
    )
    connection.execute(
        "UPDATE cases c SET ring_id = NULL WHERE c.ring_id IS NOT NULL "
        "AND NOT EXISTS (SELECT 1 FROM ring_members m WHERE m.customer_ref = c.customer_ref)"
    )
    return {
        "rings": len(rings),
        "customers": sum(len(ring.customers) for ring in rings),
        "transactions": sum(len(ring.txn_ids) for ring in rings),
        "ring_ids": [ring.ring_id for ring in rings],
    }


def _mark_absorbed(connection: psycopg.Connection, rings: list[Ring]) -> None:
    """Mark stored rings that are no longer detected on their own as merged into the ring that took them.

    Must run before the members are replaced, because it looks the old members up.

    単独では検出されなくなった保存済みのグループに、それを取り込んだグループへの merged の印を付ける。

    古いメンバーを調べるので、メンバーを入れ替える前に実行すること。
    """
    current = {ring.ring_id for ring in rings}
    home = {customer: ring.ring_id for ring in rings for customer in ring.customers}
    stored = connection.execute("SELECT ring_id FROM rings WHERE merged_into IS NULL").fetchall()
    for (ring_id,) in stored:
        if ring_id in current:
            continue
        members = connection.execute(
            "SELECT customer_ref FROM ring_members WHERE ring_id = %s", (ring_id,)
        ).fetchall()
        target = next((home[c] for (c,) in members if c in home), None)
        connection.execute(
            "UPDATE rings SET merged_into = %s, updated_at = now(), "
            "status = CASE WHEN status = 'suspected' THEN 'merged' ELSE status END WHERE ring_id = %s",
            (target, ring_id),
        )
