"""What the dispute agent does with a message that a case was closed as fraud.

For each open dispute whose transaction the message names, it records that the fraud was confirmed:
by which case, on whose word, and what it means for the dispute. A dispute of a fraud reason code
is not contested (the merchant would be arguing that the cardholder made a payment our own
analysts found to be fraud); any other dispute is only told. The status of a dispute is never
changed here: a person decides.

The message is not taken on its word. The case must be closed as fraud in the database, and only
transactions of the case's own customer count. A message sent again records nothing new.

dispute のエージェントが、「ケースが不正として閉じられた」というメッセージで行うこと。

メッセージが名指しする取引の、開いている dispute ごとに、不正が確定したことを記録する: どのケースで、
誰の判断で、dispute にとって何を意味するか。不正を理由にした dispute には反論しない
（加盟店が「本人の支払いだ」と主張することになり、自分たちのアナリストが不正と認めた事実と矛盾する）。
ほかの dispute には、知らせるだけ。
dispute の状態は、ここでは決して変えない: 決めるのは人。

メッセージの言うことを、そのまま信じない。データベースで、そのケースが不正として閉じられていること。
数えるのは、そのケースの顧客自身の取引だけ。同じメッセージがもう一度届いても、新しく記録するものはない。
"""

import uuid
from datetime import datetime
from typing import Annotated

import psycopg
from pydantic import BaseModel, ConfigDict, Field, StringConstraints

from riskcopilot.access import audit

ACTOR = "dispute-agent"
FRAUD_CATEGORY = "fraud_unauthorised"
TransactionId = Annotated[str, StringConstraints(pattern=r"^[A-Za-z0-9_.:\-]{1,64}$")]
UserId = Annotated[str, StringConstraints(pattern=r"^[A-Za-z0-9_.:\-]{1,64}$")]


class FraudConfirmed(BaseModel):
    """The data of the skill "fraud_confirmed": IDs and a time, no personal data.

    skill "fraud_confirmed" のデータ: ID と時刻だけ。個人データはない。
    """

    model_config = ConfigDict(extra="forbid")

    case_id: Annotated[int, Field(ge=1)]
    transactions: Annotated[list[TransactionId], Field(max_length=500)]
    confirmed_by: UserId
    confirmed_at: datetime


class NotConfirmed(Exception):
    """The database does not say what the message says: the task fails with this sentence.

    データベースが、メッセージの言うことを言っていない: Task は、この文で失敗する。
    """


def record(connection: psycopg.Connection, message: FraudConfirmed, task_id: uuid.UUID) -> dict:
    """Record the confirmed fraud on the open disputes of the case's transactions. The caller commits.

    Out: {"disputes": [{"dispute_id", "advice", "new"}], "transactions_ignored": n}.
    Raises `NotConfirmed` when the case is not closed as fraud.

    ケースの取引の、開いている dispute に、確定した不正を記録する。確定は呼ぶ側。
    出力: {"disputes": [...], "transactions_ignored": 数}。
    ケースが不正として閉じられていなければ `NotConfirmed`。
    """
    case = connection.execute(
        "SELECT customer_ref FROM cases WHERE case_id = %s AND status = 'closed' AND outcome = 'fraud'",
        (message.case_id,),
    ).fetchone()
    if case is None:
        raise NotConfirmed(f"Case {message.case_id} is not closed as fraud.")
    own = {
        row[0]
        for row in connection.execute(
            "SELECT txn_id FROM transactions WHERE customer_ref = %s AND txn_id = ANY(%s)",
            (case[0], message.transactions),
        )
    }
    found = connection.execute(
        "SELECT d.dispute_id, coalesce(r.category, 'unknown') FROM disputes d "
        "LEFT JOIN reason_codes r ON r.network = d.network AND r.reason_code = d.reason_code "
        "WHERE d.status = 'open' AND d.txn_id = ANY(%s) ORDER BY d.dispute_id",
        (sorted(own),),
    ).fetchall()
    told = []
    for dispute_id, category in found:
        advice = "do_not_contest" if category == FRAUD_CATEGORY else "note"
        new = connection.execute(
            "INSERT INTO dispute_findings (dispute_id, case_id, kind, stated_by, stated_at, advice, task_id) "
            "VALUES (%s, %s, 'fraud_confirmed', %s, %s, %s, %s) ON CONFLICT DO NOTHING RETURNING dispute_id",
            (dispute_id, message.case_id, message.confirmed_by, message.confirmed_at, advice, task_id),
        ).fetchone()
        if new:
            audit.append(
                connection, ACTOR, "fraud_finding_recorded", resource=f"dispute:{dispute_id}",
                detail={
                    "case_id": message.case_id, "advice": advice, "task_id": str(task_id),
                    "on_behalf_of": message.confirmed_by,
                },
            )  # fmt: skip
        told.append({"dispute_id": dispute_id, "advice": advice, "new": new is not None})
    return {"disputes": told, "transactions_ignored": len(set(message.transactions) - own)}


def findings_of(connection: psycopg.Connection, dispute_id: str) -> list[dict]:
    """What the dispute agent recorded on a dispute, newest first.

    dispute のエージェントが、ある dispute に記録したもの。新しい順。
    """
    rows = connection.execute(
        "SELECT case_id, kind, stated_by, stated_at, advice, recorded_at, assessment, assessed_at "
        "FROM dispute_findings "
        "WHERE dispute_id = %s ORDER BY recorded_at DESC",
        (dispute_id,),
    ).fetchall()
    names = (
        "case_id", "kind", "stated_by", "stated_at", "advice", "recorded_at", "assessment", "assessed_at",
    )  # fmt: skip
    return [dict(zip(names, row, strict=True)) for row in rows]
