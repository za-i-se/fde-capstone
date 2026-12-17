"""What people do about a dispute whose evidence is missing or whose deadline is near or past.

    an analyst asks the merchant for what is missing        -> request_evidence   (POL-001)
    the team lead decides with 48 hours or less left        -> decide             (POL-001, POL-002)
    the team lead records a missed deadline and its loss    -> record_overdue     (POL-002)

The database decides and writes (function `record_dispute_step`, migration 0029): who may, when,
and the audit row in the same transaction. This module checks the permission first, works out which
documents are missing (the caller cannot say), keeps clear values out of the short note, and turns a
refusal into a sentence for the person. A step never changes the dispute's status.

"The team lead" is an approver (level 1 or 2): the people who already judge what analysts propose.

証拠が足りない dispute、期限が近い dispute、期限を過ぎた dispute について、人がすること。

    アナリストが、足りないものを加盟店に依頼する          -> request_evidence   （POL-001）
    期限まで 48 時間以内に、チームリーダーが決める        -> decide             （POL-001、POL-002）
    チームリーダーが、過ぎた期限と、その損失を記録する    -> record_overdue     （POL-002）

判断と書き込みは、データベースが行う（関数 `record_dispute_step`、migration 0029）: 誰ができるか、
いつできるか、そして同じトランザクションの中の監査の行。このモジュールは、先に権限を確かめ、
足りない文書を自分で求め（呼ぶ側は指定できない）、短いメモに平文の値を入れさせず、断られたときは、
本人に見せる文にする。ステップは、dispute の状態を変えない。

「チームリーダー」は、承認者（レベル 1 か 2）: アナリストの提案を、すでに判断している人たち。
"""

from datetime import datetime

import psycopg
from psycopg.types.json import Jsonb

from riskcopilot.access.control import Access
from riskcopilot.access.roles import DECIDE_DISPUTES, REQUEST_EVIDENCE
from riskcopilot.disputes.evidence import assemble
from riskcopilot.protection.text import remaining_shapes

REQUESTED, DECIDED, OVERDUE = "evidence_requested", "decided", "overdue_recorded"
DECISIONS = ("accept", "contest")
# Why a deadline was missed. The words are the console's; the codes are what is stored.
# 期限を過ぎた理由。言葉はコンソールのもの。保存するのは、コード。
OVERDUE_REASONS = (
    "evidence_missing",
    "merchant_did_not_answer",
    "missed_by_us",
    "not_worth_contesting",
    "other",
)
NO_SUCH_DISPUTE = "No such dispute."
NOTE_MAX = 300


class StepRejected(Exception):
    """The step was not recorded. The message says why and can be shown to the person.

    ステップは記録されなかった。メッセージに理由があり、本人に見せてよい。
    """


def _checked(note: str) -> str:
    """The note, trimmed. Raises `StepRejected` when it is too long or holds a clear value.

    A request's note is shown to the merchant, a person outside the company, so it gets the check
    that guards the search index and the model. Example: "Please send the courier's receipt." passes.

    前後の空白を除いたメモ。長すぎるとき、平文の値を含むときは、`StepRejected` を出す。
    依頼のメモは、社外の人である加盟店に見せる。だから、検索の索引とモデルを守るのと同じ検査をかける。
    """
    note = (note or "").strip()
    if len(note) > NOTE_MAX:
        raise StepRejected(f"The note is longer than {NOTE_MAX} characters.")
    if remaining_shapes(note):
        raise StepRejected("A note must not hold personal or card data. Use the token or the ID instead.")
    return note


def _record(
    connection: psycopg.Connection, access: Access, user_id: str, dispute_id: str, kind: str, detail: dict,
    note: str, now: datetime,
) -> int:  # fmt: skip
    """Ask the database to record one step. Out: the step's ID.

    Raises `LookupError` for an unknown dispute; a refusal is recorded and raised as `AccessDenied`
    with the database's sentence.

    データベースに、ステップを 1 つ記録させる。出力: ステップの ID。
    知らない dispute には `LookupError`。断られたときは、それを記録し、データベースの文を持った
    `AccessDenied` を出す。
    """
    recorded, why, step = connection.execute(
        "SELECT recorded, why, step FROM record_dispute_step(%s, %s, %s, %s, %s, %s)",
        (user_id, dispute_id, kind, Jsonb(detail), note, now),
    ).fetchone()
    if why == NO_SUCH_DISPUTE:
        raise LookupError(f"no dispute {dispute_id}")
    if not recorded:
        access.deny(connection, user_id, "dispute_step", f"dispute:{dispute_id}", why, kind=kind)
    return step


def request_evidence(
    connection: psycopg.Connection, access: Access, user_id: str, dispute_id: str, note: str, now: datetime
) -> dict:
    """An analyst asks the merchant for the documents the dispute still lacks, and it is recorded.

    Which documents are asked for is worked out here from the dispute, never taken from the
    caller. Out: {"step": ID, "kinds": [...]}. The merchant sees the request on their own screen.

    アナリストが、dispute にまだ足りない文書を加盟店に依頼し、それを記録する。
    どの文書を依頼するかは、ここで dispute から求める。呼ぶ側からは受け取らない。
    出力: {"step": ID, "kinds": [...]}。加盟店には、自分の画面に依頼が見える。
    """
    access.require(connection, user_id, REQUEST_EVIDENCE, f"dispute:{dispute_id}")
    note = _checked(note)
    if connection.execute("SELECT 1 FROM disputes WHERE dispute_id = %s", (dispute_id,)).fetchone() is None:
        raise LookupError(f"no dispute {dispute_id}")
    missing = list(assemble(connection, dispute_id).missing)
    step = _record(connection, access, user_id, dispute_id, REQUESTED, {"kinds": missing}, note, now)
    return {"step": step, "kinds": missing}


def decide(
    connection: psycopg.Connection, access: Access, user_id: str, dispute_id: str, decision: str, reason: str,
    now: datetime,
) -> dict:  # fmt: skip
    """The team lead decides on an escalated dispute: accept the chargeback, or contest it.

    Accepting moves no money and changes no status; afterwards a letter is not drafted for the
    dispute. Out: {"step": ID, "decision": ...}. Raises `ValueError` for an unknown decision.

    チームリーダーが、エスカレーションされた dispute について決める: チャージバックを受け入れるか、
    反論するか。受け入れても、お金は動かず、状態も変わらない。そのあと、その dispute の手紙は
    下書きしない。出力: {"step": ID, "decision": ...}。知らない判断には `ValueError`。
    """
    access.require(connection, user_id, DECIDE_DISPUTES, f"dispute:{dispute_id}")
    if decision not in DECISIONS:
        raise ValueError(f"unknown decision {decision!r}")
    step = _record(
        connection, access, user_id, dispute_id, DECIDED, {"decision": decision}, _checked(reason), now
    )
    return {"step": step, "decision": decision}


def record_overdue(
    connection: psycopg.Connection, access: Access, user_id: str, dispute_id: str, reason: str, note: str,
    now: datetime,
) -> dict:  # fmt: skip
    """The team lead records why a deadline was missed.

    The loss is the dispute's own amount, copied by the database and never typed.

    Out: {"step": ID, "reason", "loss", "currency"}, the loss as the database recorded it.
    Raises `ValueError` for a reason that is not on the list.

    チームリーダーが、期限を過ぎた理由を記録する。損失は dispute の金額で、データベースが写す。
    出力: {"step": ID, "reason", "loss", "currency"}。損失は、データベースが記録したとおり。
    一覧にない理由には `ValueError`。
    """
    access.require(connection, user_id, DECIDE_DISPUTES, f"dispute:{dispute_id}")
    if reason not in OVERDUE_REASONS:
        raise ValueError(f"unknown reason {reason!r}")
    step = _record(connection, access, user_id, dispute_id, OVERDUE, {"reason": reason}, _checked(note), now)
    kept = connection.execute("SELECT detail FROM dispute_steps WHERE step_id = %s", (step,)).fetchone()[0]
    return {"step": step, "reason": reason, "loss": kept["loss"], "currency": kept["currency"]}


def steps_of(connection: psycopg.Connection, dispute_id: str) -> list[dict]:
    """Every step recorded on a dispute, oldest first, as staff see them.

    Example of one: {"kind": "decided", "by": "u-approver1-1", "at": ..., "detail": {"decision": "accept"},
    "note": "..."}.

    dispute に記録されたすべてのステップ。古い順。スタッフに見せる形。
    """
    rows = connection.execute(
        "SELECT step_id, kind, by_user, at, detail, note FROM dispute_steps "
        "WHERE dispute_id = %s ORDER BY at, step_id",
        (dispute_id,),
    ).fetchall()
    return [
        {"step": step, "kind": kind, "by": by, "at": at, "detail": detail, "note": note}
        for step, kind, by, at, detail, note in rows
    ]


def requests_for_merchant(connection: psycopg.Connection, dispute_id: str) -> list[dict]:
    """What a merchant user is shown: when evidence was asked for, which documents, and the note.

    Not who asked, and no other kind of step: a decision and an overdue record are the operator's own.

    加盟店のユーザーに見せるもの: いつ証拠を依頼されたか、どの文書か、そしてメモ。
    誰が依頼したかは見せない。ほかの種類のステップも見せない: 判断と、期限切れの記録は、運営側のもの。
    """
    return [
        {"at": step["at"], "kinds": step["detail"].get("kinds", []), "note": step["note"]}
        for step in steps_of(connection, dispute_id)
        if step["kind"] == REQUESTED
    ]


def decision_of(connection: psycopg.Connection, dispute_id: str) -> dict | None:
    """The team lead's latest decision on a dispute, or None.

    dispute についての、チームリーダーの最新の判断。なければ None。
    """
    decided = [step for step in steps_of(connection, dispute_id) if step["kind"] == DECIDED]
    return decided[-1] if decided else None
