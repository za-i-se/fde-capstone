"""The roles of policy POL-006 and what each of them may do.

A permission is a short name for one kind of act ("propose_refund"). A person may do it when one
of their roles holds the permission. The table below is the whole rule; nothing else in the code
decides by role name.

The audiences say what search may show a person: policies to all staff, complaints and evidence
to people who work on cases, investigation notes to analysts and level 2 approvers only. A
merchant user is not staff and sees none of it.

There is one analyst role. The brief describes analysts as one group that works alerts, rings
and disputes alike, so the role holds all of that work: case notes, and the proposal of holds,
blocks, refunds and representments (ADR 0024).

ポリシー POL-006 の役割と、それぞれができること。

権限は、1種類の行為に付けた短い名前（"propose_refund"）。その人の役割のどれかが、その権限を持っていれば、
できる。下の表が、決まりのすべて。コードのほかの場所で、役割の名前を見て決めることはない。

「見てよい範囲」は、検索がその人に何を見せてよいかを表す: ポリシーは社員全員、苦情と証拠はケースを担当する人、
調査メモはアナリストと承認者レベル2だけ。加盟店ユーザーは社員ではないので、どれも見えない。

アナリストの役割は1つ。課題文は、アナリストを、アラートも不正グループも異議も扱う1つの集団として書いている。
だから、この役割が、その仕事すべてを持つ: ケースのメモ、そして保留・停止・返金・反論の提出の提案（ADR 0024）。
"""

from collections.abc import Iterable

from riskcopilot.retrieval.chunking import CASE_WORK, RESTRICTED, STAFF

SUPPORT_AGENT = "support_agent"
ANALYST = "analyst"
APPROVER_L1 = "approver_l1"
APPROVER_L2 = "approver_l2"
MERCHANT_USER = "merchant_user"
ADMINISTRATOR = "administrator"
COMPLIANCE = "compliance"
ROLES = (SUPPORT_AGENT, ANALYST, APPROVER_L1, APPROVER_L2, MERCHANT_USER, ADMINISTRATOR, COMPLIANCE)

READ_CASES = "read_cases"
READ_DISPUTES = "read_disputes"
READ_TRANSACTIONS = "read_transactions"
READ_OWN_MERCHANT = "read_own_merchant"
SUBMIT_EVIDENCE = "submit_evidence"
SEARCH = "search"
WORK_CASES = "work_cases"
READ_RESTRICTED_NOTES = "read_restricted_notes"
WRITE_CASE_NOTES = "write_case_notes"
PROPOSE_PAYOUT_HOLD = "propose_payout_hold"
PROPOSE_BLOCK = "propose_block"
PROPOSE_REFUND = "propose_refund"
PROPOSE_REPRESENTMENT = "propose_representment"
APPROVE_SINGLE = "approve_single"
APPROVE_ANY = "approve_any"
MANAGE_USERS = "manage_users"
READ_AUDIT_LOG = "read_audit_log"
READ_ACTIONS = "read_actions"
USE_COPILOT = "use_copilot"
SUBMIT_SOURCE_FILES = "submit_source_files"
# Asking a merchant for the evidence a dispute lacks (analysts), and deciding on an escalated
# dispute or recording a missed deadline (the team lead, who is an approver here): ADR 0044.
# dispute に足りない証拠を加盟店に依頼すること（アナリスト）。エスカレーションされた dispute について
# 決めること、過ぎた期限を記録すること（チームリーダー。ここでは承認者）: ADR 0044。
REQUEST_EVIDENCE = "request_evidence"
DECIDE_DISPUTES = "decide_disputes"

_READING = {READ_CASES, READ_DISPUTES, READ_TRANSACTIONS, SEARCH, USE_COPILOT}
PERMISSIONS: dict[str, frozenset[str]] = {
    SUPPORT_AGENT: frozenset({READ_CASES, SEARCH, USE_COPILOT}),
    ANALYST: frozenset(
        _READING
        | {WORK_CASES, READ_RESTRICTED_NOTES, WRITE_CASE_NOTES, READ_ACTIONS, REQUEST_EVIDENCE}
        | {PROPOSE_PAYOUT_HOLD, PROPOSE_BLOCK, PROPOSE_REFUND, PROPOSE_REPRESENTMENT}
    ),
    APPROVER_L1: frozenset(_READING | {APPROVE_SINGLE, READ_ACTIONS, DECIDE_DISPUTES}),
    APPROVER_L2: frozenset(
        _READING | {APPROVE_SINGLE, APPROVE_ANY, READ_RESTRICTED_NOTES, READ_ACTIONS, DECIDE_DISPUTES}
    ),
    MERCHANT_USER: frozenset({READ_OWN_MERCHANT, SUBMIT_EVIDENCE}),
    ADMINISTRATOR: frozenset({MANAGE_USERS, SUBMIT_SOURCE_FILES}),
    COMPLIANCE: frozenset({READ_AUDIT_LOG, READ_ACTIONS}),
}
_AUDIENCES: dict[str, tuple[str, ...]] = {
    SUPPORT_AGENT: (STAFF, CASE_WORK),
    ANALYST: (STAFF, CASE_WORK, RESTRICTED),
    APPROVER_L1: (STAFF, CASE_WORK),
    APPROVER_L2: (STAFF, CASE_WORK, RESTRICTED),
    MERCHANT_USER: (),
    ADMINISTRATOR: (STAFF,),
    COMPLIANCE: (STAFF,),
}


def permissions_of(roles: Iterable[str]) -> frozenset[str]:
    """Everything a person with these roles may do. Example: {"compliance"} -> {"read_audit_log"}.

    これらの役割を持つ人が、できることすべて。
    """
    return frozenset().union(*(PERMISSIONS.get(role, frozenset()) for role in roles))


def audiences_for(roles: Iterable[str]) -> tuple[str, ...]:
    """What search may show a person with these roles, widest last.

    Example: {"support_agent"} -> ("staff", "case_work"); {"merchant_user"} -> ().

    これらの役割を持つ人に、検索が見せてよい範囲。
    """
    allowed = {audience for role in roles for audience in _AUDIENCES.get(role, ())}
    return tuple(audience for audience in (STAFF, CASE_WORK, RESTRICTED) if audience in allowed)
