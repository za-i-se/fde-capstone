"""What the customer's fraud case found, read for a dispute when it is shown (ADR 0045).

A dispute names a payment; the payment has a customer; the customer may have a fraud case. This
module answers one question for a dispute: what does that case say?

    fraud        the case was closed as fraud
    false_alarm  the case was closed as a false alarm
    open         the case is still being investigated
    (nothing)    the customer has no case

The answer is read from the case itself each time, so it is there whenever the dispute arrived:
a chargeback that comes in weeks after the case was closed gets it too. (The message the fraud
side sends over A2A, ADR 0039, reaches only the disputes that are open at the moment of closing.)

The finding belongs to the customer's case as a whole, not to the disputed payment alone:
`payment_alerted` says whether that payment was one of the case's alerts. Should a case ever
record a finding per transaction, this module is the one place that changes.

顧客の fraud case が何を確かめたかを、dispute を表示するときに読む（ADR 0045）。

dispute は支払いを指し、支払いには顧客がいて、顧客には fraud case があるかもしれない。このモジュールは、
dispute について 1 つの問いに答える: その case は何と言っているか。fraud（不正として閉じた）、
false_alarm（誤検知として閉じた）、open（まだ調査中）、何もなし（顧客に case がない）。

答えは、毎回 case そのものから読む。だから、dispute がいつ届いても付く: case を閉じた数週間後に届いた
chargeback にも付く。（不正の側が A2A で送るメッセージ、ADR 0039 は、閉じた瞬間に開いている dispute に
しか届かない。）

判定は、顧客の case 全体のもので、異議のある支払い 1 件だけのものではない。`payment_alerted` は、
その支払いが、その case のアラートの 1 つだったかどうか。将来、case が取引ごとに判定を記録するように
なったら、変えるのは、このモジュールだけ。
"""

from collections.abc import Sequence

import psycopg
from psycopg.rows import dict_row

VERDICTS = ("fraud", "false_alarm", "open")

# The customer's case that counts for a dispute: the open one, or else the one closed last (a
# customer has at most one open case). `payment_alerted`: the disputed payment is one of its alerts.
# dispute にとっての、顧客の case: 開いているもの。なければ、最後に閉じたもの（開いている case は、顧客ごとに
# 1 つまで）。`payment_alerted`: 異議のある支払いが、その case のアラートの 1 つ。
_QUERY = (
    "SELECT DISTINCT ON (d.dispute_id) d.dispute_id, c.case_id, c.status, c.outcome, c.closed_by, "
    "c.closed_at, c.ring_id, "
    "EXISTS (SELECT 1 FROM alerts a WHERE a.case_id = c.case_id AND a.txn_id = d.txn_id) AS payment_alerted "
    "FROM disputes d JOIN transactions t USING (txn_id) JOIN cases c ON c.customer_ref = t.customer_ref "
    "WHERE {where} ORDER BY d.dispute_id, c.status DESC, c.case_id DESC"
)


def verdicts(connection: psycopg.Connection, dispute_ids: Sequence[str] | None = None) -> dict[str, dict]:
    """For each dispute whose customer has a case: what that case found.

    In: the disputes to look at, or None for every open dispute.
    Out: dispute ID -> {"verdict", "case_id", "closed_by", "closed_at", "ring_id", "payment_alerted"};
    "verdict" is a name of `VERDICTS`. A dispute whose customer has no case is left out.
    Example: {"CB-79303": {"verdict": "fraud", "case_id": 812, "closed_by": "u-analyst-1", ...}}.

    顧客に case がある dispute ごとに、その case が確かめたこと。
    入力: 見る dispute。None なら、開いている dispute すべて。
    出力: dispute の ID -> {"verdict", "case_id", "closed_by", "closed_at", "ring_id", "payment_alerted"}。
    顧客に case がない dispute は、入らない。
    """
    if dispute_ids is None:
        where, values = "d.status = 'open'", ()
    else:
        where, values = "d.dispute_id = ANY(%s)", (list(dispute_ids),)
    with connection.cursor(row_factory=dict_row) as cursor:
        rows = cursor.execute(_QUERY.format(where=where), values).fetchall()
    return {
        row["dispute_id"]: {
            "verdict": "open" if row["status"] == "open" else row["outcome"],
            "case_id": row["case_id"],
            "closed_by": row["closed_by"],
            "closed_at": row["closed_at"],
            "ring_id": row["ring_id"],
            "payment_alerted": row["payment_alerted"],
        }
        for row in rows
    }
