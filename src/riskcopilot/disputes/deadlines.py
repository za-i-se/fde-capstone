"""Deadlines and the prioritised work queue of open disputes.

Every card network gives a date by which the merchant's answer must arrive. Missing it loses the
dispute whatever the evidence. Each open dispute is put into one of three buckets:

    overdue      the deadline has passed
    due_soon     the deadline is within the escalation window (48 hours, policy POL-002)
    later        everything else

The queue lists the open disputes with the most urgent first: by bucket, then by deadline, then
by amount. It also says, for each dispute, whether the required evidence is on file, because a
dispute that is due soon and lacks evidence needs a different action from one that is ready.

"Now" is passed in. Nothing here reads the clock, so the same data gives the same queue.

期限と、開いている異議の、優先順位つきの作業キュー。

カードネットワークは、加盟店の回答が届くべき期日を示す。それを過ぎると、証拠があっても異議に負ける。
開いている異議を、3つの区分のどれかに入れる: overdue（期限を過ぎた）、due_soon（期限が、
エスカレーションの時間（48 時間。ポリシー POL-002）以内）、later（それ以外）。

キューは、開いている異議を、急ぐものから並べる: 区分、期限、金額の順。異議ごとに、必要な証拠が
そろっているかも示す。期限が近くて証拠が足りない異議と、準備ができている異議とでは、
取るべき行動が違うため。

「今」は、引数で受け取る。ここでは時計を読まないので、同じデータからは同じキューができる。
"""

from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from decimal import Decimal

import psycopg

from riskcopilot.config import Settings

# Disputes this close to their deadline are escalated (policy POL-002; a test compares the two).
# 期限までの残りがこの時間以内の異議は、エスカレーションする（ポリシー POL-002。テストで比べる）。
ESCALATION_HOURS = 48
BUCKETS = ("overdue", "due_soon", "later")


def now_for(settings: Settings) -> datetime:
    """The moment to treat as "now": the configured APP_NOW, or the real time in UTC.

    「今」として扱う時点: 設定された APP_NOW。なければ、本当の時刻（UTC）。
    """
    return settings.app_now or datetime.now(UTC)


def bucket_of(due_at: datetime, now: datetime) -> str:
    """The bucket of a deadline. Example: due in 47 hours -> "due_soon"; due an hour ago -> "overdue".

    期限の区分。例: 47 時間後が期限 → "due_soon"、1時間前が期限 → "overdue"。
    """
    if due_at < now:
        return "overdue"
    if due_at <= now + timedelta(hours=ESCALATION_HOURS):
        return "due_soon"
    return "later"


@dataclass(frozen=True)
class QueueItem:
    """One open dispute in the work queue.

    `category` is our dispute category for the network's reason code ("unknown" if the code is
    not in the reference table). `missing_evidence` lists the required documents not on file.

    作業キューの中の、開いている異議1件。

    `category` は、ネットワークの理由コードに対応する、こちらの異議の種類（参照データの表にない
    コードなら "unknown"）。`missing_evidence` は、必要なのに届いていない文書の一覧。
    """

    dispute_id: str
    merchant_id: str
    txn_id: str
    network: str
    reason_code: str
    category: str
    amount: Decimal
    currency: str
    due_at: datetime
    hours_left: float
    bucket: str
    required_evidence: tuple[str, ...]
    missing_evidence: tuple[str, ...]

    @property
    def evidence_complete(self) -> bool:
        """Whether every required document is on file.

        必要な文書が、すべて届いているかどうか。
        """
        return not self.missing_evidence


_QUEUE_SQL = """
SELECT d.dispute_id, d.merchant_id, d.txn_id, d.network, d.reason_code, r.category,
       d.amount, d.currency, d.due_at, r.required_evidence, e.types
FROM disputes d
LEFT JOIN reason_codes r ON r.network = d.network AND r.reason_code = d.reason_code
LEFT JOIN (
    SELECT dispute_id, array_agg(DISTINCT declared_type) AS types
    FROM documents WHERE kind = 'evidence' AND extraction <> 'unreadable'
    GROUP BY dispute_id
) e ON e.dispute_id = d.dispute_id
WHERE d.status = 'open'
  AND NOT EXISTS (
      SELECT 1 FROM actions a
      WHERE a.action_type = 'representment' AND a.target = d.dispute_id
        AND a.status IN ('executed', 'verified')
  )
"""


def work_queue(connection: psycopg.Connection, now: datetime) -> list[QueueItem]:
    """The open disputes, most urgent first.

    In: a connection and the moment to treat as now.
    Out: one `QueueItem` per open dispute, ordered by bucket (overdue, due soon, later), then by
    deadline, then by amount (larger first), then by ID.

    開いている異議を、急ぐものから並べて返す。

    入力: 接続と、「今」として扱う時点。
    出力: 開いている異議1件につき `QueueItem` を1つ。並びは、区分（期限切れ、期限が近い、それ以外）、
    期限、金額（大きい順）、ID の順。
    """
    items = []
    for row in connection.execute(_QUEUE_SQL):
        dispute_id, merchant, txn, network, code, category, amount, currency, due_at, required, on_file = row
        required = tuple(required or ())
        items.append(
            QueueItem(
                dispute_id,
                merchant,
                txn,
                network,
                code,
                category or "unknown",
                amount,
                currency,
                due_at,
                round((due_at - now).total_seconds() / 3600, 1),
                bucket_of(due_at, now),
                required,
                tuple(name for name in required if name not in set(on_file or ())),
            )
        )
    return sorted(items, key=lambda i: (BUCKETS.index(i.bucket), i.due_at, -i.amount, i.dispute_id))


def at_risk(connection: psycopg.Connection, now: datetime) -> list[QueueItem]:
    """The open disputes that are overdue or will miss their deadline within the escalation window.

    This answers "which open disputes will miss their response deadline in the next 48 hours?".

    期限を過ぎたか、エスカレーションの時間のうちに期限が来る、開いている異議。

    「48 時間以内に回答の期限が切れる、開いている異議はどれか」への答えになる。
    """
    return [item for item in work_queue(connection, now) if item.bucket != "later"]
