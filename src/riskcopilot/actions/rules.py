"""The fixed facts about privileged actions: the types, who proposes which, and how each is undone.

The numbers of approval (how much needs how many approvers) are not here. They are in the
database table `approval_limits`, read by the database function `approval_requirement`; this
module only asks the database. A test keeps the numbers equal to those of the policies.

特権操作についての、決まった事実: 種類、誰がどれを提案できるか、それぞれの取り消し方。

承認の数字（いくらなら承認者が何人要るか）は、ここにはない。データベースの表 `approval_limits` にあり、
データベースの関数 `approval_requirement` が読む。このモジュールは、データベースに尋ねるだけ。
数字がポリシーの数字と同じであることは、テストが保つ。
"""

from dataclasses import dataclass
from decimal import Decimal

import psycopg

from riskcopilot.access.roles import (
    PROPOSE_BLOCK,
    PROPOSE_PAYOUT_HOLD,
    PROPOSE_REFUND,
    PROPOSE_REPRESENTMENT,
)

PAYOUT_HOLD = "payout_hold"
REFUND = "refund"
BLOCK_CARD = "block_card"
BLOCK_ACCOUNT = "block_account"
BLOCK_MERCHANT = "block_merchant"
REPRESENTMENT = "representment"
ACTION_TYPES = (PAYOUT_HOLD, REFUND, BLOCK_CARD, BLOCK_ACCOUNT, BLOCK_MERCHANT, REPRESENTMENT)

PROPOSED, APPROVED, REJECTED = "proposed", "approved", "rejected"
EXECUTED, VERIFIED, REVERSED = "executed", "verified", "reversed"

# The permission a person needs to propose each type (policy POL-006).
# 各種類を提案するのに必要な権限（ポリシー POL-006）。
PROPOSE_PERMISSION = {
    PAYOUT_HOLD: PROPOSE_PAYOUT_HOLD,
    REFUND: PROPOSE_REFUND,
    BLOCK_CARD: PROPOSE_BLOCK,
    BLOCK_ACCOUNT: PROPOSE_BLOCK,
    BLOCK_MERCHANT: PROPOSE_BLOCK,
    REPRESENTMENT: PROPOSE_REPRESENTMENT,
}

# The policy each type is governed by. It is part of the evidence of every proposal.
# 各種類を定めているポリシー。どの提案でも、証拠の一部になる。
POLICY_OF = {
    PAYOUT_HOLD: "POL-004",
    REFUND: "POL-003",
    BLOCK_CARD: "POL-005",
    BLOCK_ACCOUNT: "POL-005",
    BLOCK_MERCHANT: "POL-005",
    REPRESENTMENT: "POL-001",
}

# How each action is undone if it turns out to be wrong. The sentences follow the policies.
# 誤りだと分かったときに、それぞれの操作をどう取り消すか。文は、ポリシーに沿っている。
ROLLBACK_PLAN = {
    PAYOUT_HOLD: (
        "Release the hold: the held amount is paid out with the next settlement. "
        "The release is a privileged action of its own and needs the same approvals."
    ),
    REFUND: (
        "Reverse the refund: a new debit to the customer with their consent, or recovery from the "
        "merchant under the merchant agreement. The reversal needs the same approvals."
    ),
    BLOCK_CARD: "Remove the block through the same approval path. The card can be used again at once.",
    BLOCK_ACCOUNT: (
        "Remove the block through the same approval path. The customer is informed and can pay again at once."
    ),
    BLOCK_MERCHANT: (
        "Remove the block through the same approval path. The merchant can take payments again at once; "
        "payments refused in the meantime are not recovered."
    ),
    REPRESENTMENT: (
        "A submitted representment cannot be withdrawn. A correction is sent to the network as a new "
        "submission before the deadline."
    ),
}
REVERSAL_ROLLBACK_PLAN = "Propose the original action again; it goes through the approval path anew."

# What taking an action back does. Part of the expected impact of a reversal.
# 操作を元に戻すと何が起きるか。取り消しの「影響の見込み」の一部になる。
REVERSAL_EFFECT = {
    PAYOUT_HOLD: "The hold is released; the held amount is paid out with the next settlement.",
    REFUND: "The refund amount is recovered from the customer with their consent, or from the merchant.",
    BLOCK_CARD: "The card can be used again at once.",
    BLOCK_ACCOUNT: "The customer can pay again at once.",
    BLOCK_MERCHANT: "The merchant can take payments again at once.",
}


@dataclass(frozen=True)
class Requirement:
    """The approvals an action needs, and the sentence that says why.

    操作に必要な承認と、その理由を述べる文。
    """

    approvals: int
    level2: bool
    basis: str


def limits_in_force(connection: psycopg.Connection) -> tuple[str, dict]:
    """The version and the numbers of approval that are in force now.

    Example: ("approval-limits-1", {"refund_no_approval_max": 5000, ...}).

    いま有効な、承認の数字とその版。
    """
    return connection.execute("SELECT version, limits FROM approval_limits_in_force()").fetchone()


def requirement(
    connection: psycopg.Connection, action_type: str, amount: Decimal | None, days: int | None
) -> Requirement:
    """Ask the database which approvals an action of this type, amount and length would need.

    For a refund, `amount` is the total refunded to the purchase, this refund included.
    Example: ("refund", 7000, None) -> Requirement(1, False, "Refunds to this purchase total ...").

    この種類・金額・日数の操作に、どの承認が要るかを、データベースに尋ねる。
    返金では、`amount` は、その購入への返金の合計（この返金を含む）。
    """
    row = connection.execute(
        "SELECT r.approvals, r.level2, r.basis FROM approval_limits_in_force() l, "
        "approval_requirement(%s, %s::numeric, %s::integer, l.limits) r",
        (action_type, amount, days),
    ).fetchone()
    return Requirement(*row)
