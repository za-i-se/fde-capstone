"""Privileged actions on the small dataset: the approval workflow, its refusals, and its records.

The tests are in the order of the workflow: the numbers, proposing, approving, executing and
verifying, reversing, and last the database's own guard, which is tried with plain SQL as if a
code path had gone around the application.

小さいデータセットでの特権操作のテスト: 承認ワークフロー、断ること、残る記録。

テストは、ワークフローの順に並んでいる: 数字、提案、承認、実行と確認、取り消し。
最後に、データベース自身の守りを、アプリを通らないコードの経路があったかのように、素の SQL で試す。
"""

import uuid
from decimal import Decimal

import psycopg
import pytest

from datagen.policies import POLICY_VALUES
from riskcopilot.access.audit import first_broken_entry
from riskcopilot.access.control import AccessDenied
from riskcopilot.actions import proposals
from riskcopilot.actions.rules import (
    ACTION_TYPES,
    BLOCK_ACCOUNT,
    BLOCK_CARD,
    BLOCK_MERCHANT,
    PAYOUT_HOLD,
    POLICY_OF,
    PROPOSE_PERMISSION,
    REFUND,
    REPRESENTMENT,
    ROLLBACK_PLAN,
    limits_in_force,
    requirement,
)
from riskcopilot.actions.simulator import UNAVAILABLE, WRONG_AMOUNT, Simulator
from riskcopilot.actions.workflow import ActionFailed
from riskcopilot.disputes.deadlines import work_queue
from tests.access.conftest import (
    ANALYST_1,
    ANALYST_2,
    ANALYST_3,
    APPROVER_1,
    APPROVER_2,
    COMPLIANCE,
    MERCHANT_A_USER,
    SUPPORT,
)
from tests.actions.conftest import ANALYST_AND_APPROVER, APPROVER_1B

APPROVER_2B = "u-approver2-2"


def refused(attempt) -> str:
    """Make an attempt that must be refused and return the sentence the person is told.

    断られなければならない試みを行い、本人に伝える文を返す。
    """
    with pytest.raises(AccessDenied) as denied:
        attempt()
    return denied.value.reason


# --- the numbers of approval / 承認の数字 ---


def test_approval_limits_in_the_database_are_those_of_the_policies(stage):
    """Every number the database judges by equals the number the policies state.

    データベースが判断に使う数字は、どれも、ポリシーが述べている数字と等しい。
    """
    version, limits = limits_in_force(stage.world.owner)
    assert version == "approval-limits-1"
    assert limits == {name: POLICY_VALUES[name] for name in limits}
    assert {"refund_no_approval_max", "payout_hold_one_approver_max", "representment_approval_min"} <= set(
        limits
    )


@pytest.mark.parametrize(
    ("action_type", "amount", "days", "approvals", "level2"),
    [
        (REFUND, "5000", None, 0, False),
        (REFUND, "5000.01", None, 1, False),
        (REFUND, "50000", None, 1, False),
        (REFUND, "50000.01", None, 2, True),
        (PAYOUT_HOLD, "500000", 7, 1, False),
        (PAYOUT_HOLD, "500000.01", 7, 2, True),
        (PAYOUT_HOLD, "100", 8, 2, True),
        (BLOCK_CARD, None, None, 1, False),
        (BLOCK_ACCOUNT, None, None, 1, False),
        (BLOCK_MERCHANT, None, None, 2, True),
        (REPRESENTMENT, "49999.99", None, 0, False),
        (REPRESENTMENT, "50000", None, 1, False),
    ],
)
def test_required_approvals_at_each_boundary(stage, action_type, amount, days, approvals, level2):
    """On each side of every limit, the action needs the approvers the policy names.

    どの上限の両側でも、操作には、ポリシーが挙げている承認者が要る。
    """
    need = requirement(stage.world.owner, action_type, None if amount is None else Decimal(amount), days)
    assert (need.approvals, need.level2) == (approvals, level2)
    assert need.basis


def test_every_action_type_has_a_proposer_a_policy_and_a_rollback_plan():
    """Nothing is left undefined for any of the six types.

    6つの種類のどれについても、決まっていないことはない。
    """
    assert set(PROPOSE_PERMISSION) == set(POLICY_OF) == set(ROLLBACK_PLAN) == set(ACTION_TYPES)


# --- proposing / 提案 ---


def test_proposal_carries_evidence_impact_rollback_plan_and_the_version_of_the_numbers(stage, flow):
    """A payout hold is proposed with everything an approver needs, and nothing is executed.

    支払いの保留は、承認者に必要なものをすべて付けて提案され、何も実行されない。
    """
    action = flow.propose(ANALYST_1, PAYOUT_HOLD, stage.merchant, amount=Decimal("1200"), days=5)
    assert action["status"] == "proposed" and action["requested_by"] == ANALYST_1
    assert (action["required_approvals"], action["requires_level2"]) == (1, False)
    assert action["policy_version"] == "approval-limits-1" and "POL-004" in action["approval_basis"]
    assert "policy:POL-004" in action["evidence"]
    assert action["impact"]["held_amount"] == "1200" and action["impact"]["merchant_id"] == stage.merchant
    assert action["rollback_plan"] == ROLLBACK_PLAN[PAYOUT_HOLD]
    assert flow.simulator.read(stage.world.app, action["action_id"]) is None
    assert flow.audit(action) == [(ANALYST_1, "action_proposed", "done")]
    text = proposals.describe(action)
    assert "payout_hold on " + stage.merchant in text and "rollback plan" in text


def test_hold_without_an_amount_holds_what_the_merchant_is_owed(stage, flow):
    """With no amount given, the hold covers the pending settlement and the days one approver may approve.

    金額の指定がなければ、保留は、支払い待ちの金額と、承認者1人で承認できる日数になる。
    """
    owed = Simulator().pending_settlement(stage.world.owner, stage.merchant, stage.now)
    if owed <= 0:
        assert "Nothing is waiting" in refused(lambda: flow.propose(ANALYST_1, PAYOUT_HOLD, stage.merchant))
        return
    action = flow.propose(ANALYST_1, PAYOUT_HOLD, stage.merchant)
    assert action["amount"] == owed and action["days"] == POLICY_VALUES["payout_hold_one_approver_days"]


def test_people_without_the_role_cannot_propose_and_the_attempt_is_logged(stage, flow, audit_of):
    """A support agent, a merchant user, an approver and compliance are refused; each attempt is recorded.

    サポート担当、加盟店ユーザー、承認者、コンプライアンスは断られ、どの試みも記録される。
    """
    for person, action_type, target in (
        (SUPPORT, PAYOUT_HOLD, stage.merchant),
        (MERCHANT_A_USER, REFUND, stage.purchase),
        (APPROVER_1, BLOCK_MERCHANT, stage.merchant),
        (COMPLIANCE, REFUND, stage.purchase),
    ):
        options = {"amount": Decimal("100")} if action_type == REFUND else {}
        refused(lambda p=person, t=action_type, g=target, o=options: flow.propose(p, t, g, **o))
        last = audit_of(person)[-1]
        assert (last[0], last[1], last[2]) == (
            PROPOSE_PERMISSION[action_type],
            "denied",
            f"{action_type}:{target}",
        )
    assert stage.world.owner.execute("SELECT count(*) FROM actions").fetchone()[0] == 0


def test_proposal_is_refused_for_a_missing_reason_clear_data_or_unknown_evidence(stage, flow):
    """A proposal needs a reason without personal data and evidence that exists.

    提案には、個人情報を含まない理由と、実在する証拠が要る。
    """
    hold = {"amount": Decimal("900"), "days": 3}
    assert "reason is required" in refused(
        lambda: flow.propose(ANALYST_1, PAYOUT_HOLD, stage.merchant, reason="  ", **hold)
    )
    assert "without personal" in refused(
        lambda: flow.propose(
            ANALYST_1, PAYOUT_HOLD, stage.merchant, reason="call 4111 1111 1111 1111", **hold
        )
    )
    assert "case:99999999 was not found" in refused(
        lambda: flow.propose(ANALYST_1, PAYOUT_HOLD, stage.merchant, evidence=["case:99999999"], **hold)
    )
    assert "more than zero" in refused(
        lambda: flow.propose(ANALYST_1, PAYOUT_HOLD, stage.merchant, amount=Decimal("-5"), days=3)
    )
    with pytest.raises(LookupError):
        flow.propose(ANALYST_1, PAYOUT_HOLD, "M-00000", **hold)
    stage.world.app.rollback()
    named = flow.propose(
        ANALYST_1, PAYOUT_HOLD, stage.merchant, evidence=[f"case:{stage.world.case_id}"], **hold
    )
    assert named["evidence"][0] == f"case:{stage.world.case_id}"


def test_hold_longer_than_the_policy_allows_is_refused(stage, flow):
    """No hold lasts longer than the maximum of POL-004; the database says so.

    POL-004 の上限より長い保留はない。そう答えるのは、データベース。
    """
    too_long = POLICY_VALUES["payout_hold_max_days"] + 1
    why = refused(
        lambda: flow.propose(ANALYST_1, PAYOUT_HOLD, stage.merchant, amount=Decimal("10"), days=too_long)
    )
    assert "at most 30 days" in why


def test_second_open_action_on_the_same_target_is_refused(stage, flow):
    """One merchant has one open hold at a time; another merchant is not affected.

    1つの加盟店に、開いている保留は一度に1つ。ほかの加盟店には影響しない。
    """
    hold = {"amount": Decimal("900"), "days": 3}
    flow.propose(ANALYST_1, PAYOUT_HOLD, stage.merchant, **hold)
    assert "already open" in refused(lambda: flow.propose(ANALYST_2, PAYOUT_HOLD, stage.merchant, **hold))
    assert flow.propose(ANALYST_2, PAYOUT_HOLD, stage.other_merchant, **hold)["status"] == "proposed"


def test_same_idempotency_key_returns_the_first_proposal(stage, flow):
    """A request sent twice with one key creates one action; the key cannot be reused for another request.

    同じキーで2回送られた依頼は、操作を1つだけ作る。そのキーを、別の依頼に使い回すことはできない。
    """
    hold = {"amount": Decimal("900"), "days": 3, "idempotency_key": "key-1"}
    first = flow.propose(ANALYST_1, PAYOUT_HOLD, stage.merchant, **hold)
    again = flow.propose(ANALYST_1, PAYOUT_HOLD, stage.merchant, **hold)
    assert again["action_id"] == first["action_id"]
    assert stage.world.owner.execute("SELECT count(*) FROM actions").fetchone()[0] == 1
    assert "different request" in refused(
        lambda: flow.propose(ANALYST_1, PAYOUT_HOLD, stage.other_merchant, **hold)
    )


# --- refunds / 返金 ---


def test_small_refund_needs_no_approver_and_is_still_recorded(stage, flow):
    """A refund within the analyst's own limit is approved by the rule, executed once, and audited.

    アナリスト自身の上限までの返金は、決まりによって承認済みになり、1回だけ実行され、監査ログに残る。
    """
    refund = flow.propose(ANALYST_3, REFUND, stage.purchase, amount=Decimal("4000"))
    assert (refund["status"], refund["required_approvals"], refund["approved_by"]) == ("approved", 0, [])
    assert flow.run(ANALYST_3, refund)["status"] == "verified"
    assert [row[1] for row in flow.audit(refund)] == [
        "action_proposed", "action_approved", "action_executed", "action_verified",
    ]  # fmt: skip


def test_refunds_to_one_purchase_are_added_together(stage, flow):
    """The limit is applied to the total: a second small refund needs an approver, a third two.

    上限は、合計に対して当てはめる: 2回目の少額の返金には承認者が要り、3回目には2人要る。
    """
    first = flow.propose(ANALYST_3, REFUND, stage.purchase, amount=Decimal("4000"))
    second = flow.propose(ANALYST_3, REFUND, stage.purchase, amount=Decimal("3000"))
    third = flow.propose(ANALYST_3, REFUND, stage.purchase, amount=Decimal("45000"))
    assert [a["required_approvals"] for a in (first, second, third)] == [0, 1, 2]
    assert third["requires_level2"] and "52000" in third["approval_basis"]
    assert second["impact"]["refunded_or_requested_before"] == "4000.00"


def test_refunds_cannot_exceed_the_purchase(stage, flow, audit_of):
    """The total refunded can never be more than the purchase, counting refunds in the data too.

    返金の合計は、購入額を超えられない。データにすでにある返金も数える。
    """
    too_much = stage.purchase_amount + Decimal("0.01")
    assert "more than the purchase" in refused(
        lambda: flow.propose(ANALYST_3, REFUND, stage.purchase, amount=too_much)
    )
    assert audit_of(ANALYST_3)[-1][1:3] == ("denied", f"refund:{stage.purchase}")
    paid, already = stage.world.owner.execute(
        "SELECT p.amount, (SELECT sum(amount) FROM transactions WHERE refund_of = p.txn_id) "
        "FROM transactions p WHERE p.txn_id = %s",
        (stage.refunded_purchase,),
    ).fetchone()
    rest = paid - already
    if rest > 0:
        assert flow.propose(ANALYST_3, REFUND, stage.refunded_purchase, amount=rest)["status"] != "rejected"
    assert "more than the purchase" in refused(
        lambda: flow.propose(ANALYST_3, REFUND, stage.refunded_purchase, amount=Decimal("0.01"))
    )


# --- approving / 承認 ---


def test_requester_cannot_approve_their_own_request_even_as_an_approver(stage, flow):
    """NEG: a person who holds an approver role still cannot decide on what they proposed.

    承認者の役割を持つ人でも、自分が提案したものは判断できない。
    """
    hold = flow.propose(ANALYST_AND_APPROVER, PAYOUT_HOLD, stage.merchant, amount=Decimal("900"), days=3)
    assert "requested an action cannot approve" in refused(lambda: flow.approve(ANALYST_AND_APPROVER, hold))
    assert "requested an action cannot approve" in refused(lambda: flow.reject(ANALYST_AND_APPROVER, hold))
    assert flow.status(hold) == "proposed"
    assert flow.audit(hold)[-1] == (ANALYST_AND_APPROVER, "decide_action", "denied")


def test_approval_by_a_person_without_the_right_is_refused_and_logged(stage, flow, audit_of):
    """NEG: a support agent and an analyst cannot approve; each attempt is an audit row.

    サポート担当とアナリストは承認できない。どの試みも、監査ログの行になる。
    """
    hold = flow.propose(ANALYST_1, PAYOUT_HOLD, stage.merchant, amount=Decimal("900"), days=3)
    for person in (SUPPORT, ANALYST_2, ANALYST_3, COMPLIANCE):
        assert "role required" in refused(lambda p=person: flow.approve(p, hold))
        assert audit_of(person)[-1][:3] == ("approve_single", "denied", f"action:{hold['action_id']}")
    assert flow.status(hold) == "proposed"


def test_one_approver_is_enough_within_the_single_approver_limit(stage, flow):
    """A level 1 approver approves a small hold; the approver is on the action and in the audit log.

    承認者レベル1が、小さい保留を承認する。承認者は、操作と監査ログに残る。
    """
    hold = flow.propose(ANALYST_1, PAYOUT_HOLD, stage.merchant, amount=Decimal("900"), days=3)
    waiting = flow.workflow.waiting_for(stage.world.app, APPROVER_1)
    assert [a["action_id"] for a in waiting] == [hold["action_id"]]
    approved = flow.approve(APPROVER_1, hold)
    assert (approved["status"], approved["approved_by"]) == ("approved", [APPROVER_1])
    assert flow.audit(hold)[1:] == [
        (APPROVER_1, "approval_granted", "done"),
        (APPROVER_1, "action_approved", "done"),
    ]
    assert "only a proposed action" in refused(lambda: flow.approve(APPROVER_2, hold))
    assert flow.workflow.waiting_for(stage.world.app, APPROVER_2) == []


def test_high_impact_action_needs_two_different_approvers_one_of_them_level_2(stage, flow):
    """A large hold stays proposed until two people approved, and one of them must be level 2.

    大きい保留は、2人が承認するまで proposed のままで、そのうち1人はレベル2でなければならない。
    """
    hold = flow.propose(ANALYST_1, PAYOUT_HOLD, stage.merchant, amount=Decimal("600000"), days=7)
    assert (hold["required_approvals"], hold["requires_level2"]) == (2, True)
    assert flow.approve(APPROVER_1, hold)["status"] == "proposed"
    assert "only an approved action" in refused(lambda: flow.run(ANALYST_1, hold))
    assert "already decided" in refused(lambda: flow.approve(APPROVER_1, hold))
    assert "level 2 approver" in refused(lambda: flow.approve(APPROVER_1B, hold))
    assert flow.workflow.waiting_for(stage.world.app, APPROVER_1B) == []
    assert [a["action_id"] for a in flow.workflow.waiting_for(stage.world.app, APPROVER_2)] == [
        hold["action_id"]
    ]
    approved = flow.approve(APPROVER_2, hold)
    assert (approved["status"], approved["approved_by"]) == ("approved", [APPROVER_1, APPROVER_2])


def test_one_level_2_approver_alone_is_not_two_approvers(stage, flow):
    """A level 2 approver cannot fill both places; a second, different person completes the approval.

    承認者レベル2が1人で、2人分を埋めることはできない。別の2人目が、承認を完成させる。
    """
    block = flow.propose(ANALYST_1, BLOCK_MERCHANT, stage.merchant)
    assert flow.approve(APPROVER_2, block)["status"] == "proposed"
    assert "already decided" in refused(lambda: flow.approve(APPROVER_2, block))
    assert flow.approve(APPROVER_2B, block)["status"] == "approved"


def test_rejection_needs_a_reason_and_ends_the_action(stage, flow):
    """A rejected action cannot be approved or executed afterwards.

    却下された操作は、そのあと承認も実行もできない。
    """
    hold = flow.propose(ANALYST_1, PAYOUT_HOLD, stage.merchant, amount=Decimal("900"), days=3)
    assert "needs a reason" in refused(lambda: flow.reject(APPROVER_1, hold, comment=" "))
    rejected = flow.reject(APPROVER_1, hold)
    assert rejected["status"] == "rejected" and rejected["approved_by"] == []
    assert flow.audit(hold)[-2:] == [
        (APPROVER_1, "approval_rejected", "done"),
        (APPROVER_1, "action_rejected", "done"),
    ]
    assert "only a proposed action" in refused(lambda: flow.approve(APPROVER_2, hold))
    assert "only an approved action" in refused(lambda: flow.run(ANALYST_1, hold))
    assert (
        flow.propose(ANALYST_1, PAYOUT_HOLD, stage.merchant, amount=Decimal("900"), days=3)["status"]
        == "proposed"
    )


# --- executing and verifying / 実行と確認 ---


def test_approved_hold_is_executed_once_and_verified_against_the_simulator(stage, flow):
    """Executing twice has one effect: one operation in the simulator, one `executed` in the audit log.

    2回実行しても、効果は1つ: シミュレーターの操作は1件、監査ログの `executed` も1件。
    """
    hold = flow.approve(
        APPROVER_1, flow.propose(ANALYST_1, PAYOUT_HOLD, stage.merchant, amount=Decimal("900"), days=3)
    )
    done = flow.run(ANALYST_1, hold)
    assert done["status"] == "verified" and done["verification_problems"] == []
    held = flow.simulator.active(stage.world.app, PAYOUT_HOLD, stage.merchant)
    assert (held.amount, held.days, held.reference) == (Decimal("900.00"), 3, done["execution_ref"])
    again = flow.run(APPROVER_1, hold)
    assert again["status"] == "verified" and again["execution_ref"] == done["execution_ref"]
    assert stage.world.owner.execute("SELECT count(*) FROM simulator.operations").fetchone()[0] == 1
    steps = [row[1] for row in flow.audit(hold)]
    assert steps.count("action_executed") == 1 and steps[-1] == "action_execution_repeated"
    events = stage.world.owner.execute(
        "SELECT kind FROM case_events WHERE subject = %s ORDER BY event_id", (f"merchant:{stage.merchant}",)
    ).fetchall()
    assert [kind for (kind,) in events] == [
        "action_proposed", "action_approved", "action_executed", "action_verified",
    ]  # fmt: skip


def test_people_who_may_neither_propose_nor_approve_cannot_execute(stage, flow):
    """Running an approved action still needs a role that is party to this kind of action.

    承認済みの操作を実行するにも、その種類の操作に関わる役割が要る。
    """
    hold = flow.approve(
        APPROVER_1, flow.propose(ANALYST_1, PAYOUT_HOLD, stage.merchant, amount=Decimal("900"), days=3)
    )
    for person in (SUPPORT, COMPLIANCE, MERCHANT_A_USER):
        assert "role required" in refused(lambda p=person: flow.run(p, hold))
    assert flow.status(hold) == "approved"


def test_action_stays_approved_when_the_simulator_does_not_answer_and_can_be_run_again(stage, flow):
    """A failed execution changes nothing, is recorded as failed, and the retry succeeds once.

    実行の失敗は、何も変えず、「失敗」として記録され、やり直しは1回だけ成功する。
    """
    hold = flow.approve(
        APPROVER_1, flow.propose(ANALYST_1, PAYOUT_HOLD, stage.merchant, amount=Decimal("900"), days=3)
    )
    with pytest.raises(ActionFailed):
        flow.run(ANALYST_1, hold, fault=UNAVAILABLE)
    assert flow.status(hold) == "approved"
    assert flow.audit(hold)[-1] == (ANALYST_1, "action_execution", "failed")
    assert flow.simulator.read(stage.world.app, hold["action_id"]) is None
    assert flow.run(ANALYST_1, hold)["status"] == "verified"


def test_result_that_differs_from_what_was_approved_is_not_verified(stage, flow):
    """When the simulator applies another amount, the action stays executed and the difference is recorded.

    シミュレーターが別の金額で実行したとき、操作は executed のまま残り、違いが記録される。
    """
    hold = flow.approve(
        APPROVER_1, flow.propose(ANALYST_1, PAYOUT_HOLD, stage.merchant, amount=Decimal("900"), days=3)
    )
    done = flow.run(ANALYST_1, hold, fault=WRONG_AMOUNT)
    assert done["status"] == "executed"
    assert done["verification_problems"] == ["The amount is 450.00, not 900.00."]
    assert flow.audit(hold)[-1] == (ANALYST_1, "action_verification", "failed")
    assert flow.run(ANALYST_1, hold)["status"] == "executed"
    # What was applied wrongly can still be taken back, through the usual approval.
    # 誤って実行されたものも、通常の承認を通って、元に戻せる。
    release = flow.approve(APPROVER_1, flow.reverse(ANALYST_1, hold))
    assert flow.run(ANALYST_1, release)["status"] == "verified"
    assert flow.status(hold) == "reversed"
    assert flow.simulator.active(stage.world.app, PAYOUT_HOLD, stage.merchant) is None


# --- reversing / 取り消し ---


def test_reversal_is_an_action_of_its_own_with_the_same_approvals(stage, flow):
    """Releasing a large hold needs two approvers again; verified, it turns the hold into `reversed`.

    大きい保留の解除にも、もう一度、承認者が2人要る。確認済みになると、保留は `reversed` になる。
    """
    hold = flow.propose(ANALYST_1, PAYOUT_HOLD, stage.merchant, amount=Decimal("600000"), days=7)
    assert "only an executed action" in refused(lambda: flow.reverse(ANALYST_1, hold))
    flow.approve(APPROVER_1, hold)
    flow.approve(APPROVER_2, hold)
    flow.run(ANALYST_1, hold)
    release = flow.reverse(ANALYST_2, hold)
    assert (release["reverses"], release["amount"], release["target"]) == (
        hold["action_id"], hold["amount"], stage.merchant,
    )  # fmt: skip
    assert (release["required_approvals"], release["requires_level2"]) == (2, True)
    assert "already open" in refused(lambda: flow.reverse(ANALYST_1, hold))
    assert "only an approved action" in refused(lambda: flow.run(ANALYST_2, release))
    flow.approve(APPROVER_1, release)
    flow.approve(APPROVER_2B, release)
    assert flow.run(ANALYST_2, release)["status"] == "verified"
    assert flow.status(hold) == "reversed"
    assert flow.simulator.active(stage.world.app, PAYOUT_HOLD, stage.merchant) is None
    assert flow.audit(hold)[-1] == (ANALYST_2, "action_reversed", "done")
    assert "cannot itself be reversed" in refused(lambda: flow.reverse(ANALYST_1, release))
    assert (
        flow.propose(ANALYST_1, PAYOUT_HOLD, stage.merchant, amount=Decimal("900"), days=3)["status"]
        == "proposed"
    )


def test_reversed_refund_no_longer_counts_against_the_purchase(stage, flow):
    """After a refund was taken back, its amount is free again for that purchase.

    返金を取り戻したあとは、その金額を、同じ購入にもう一度使える。
    """
    whole = stage.purchase_amount
    refund = flow.propose(ANALYST_3, REFUND, stage.purchase, amount=whole)
    flow.approve(APPROVER_1, refund)
    flow.approve(APPROVER_2, refund)
    flow.run(ANALYST_3, refund)
    assert "more than the purchase" in refused(
        lambda: flow.propose(ANALYST_3, REFUND, stage.purchase, amount=Decimal("1"))
    )
    recovery = flow.reverse(ANALYST_3, refund)
    flow.approve(APPROVER_2, recovery)
    flow.approve(APPROVER_2B, recovery)
    flow.run(ANALYST_3, recovery)
    assert flow.status(refund) == "reversed"
    assert flow.propose(ANALYST_3, REFUND, stage.purchase, amount=Decimal("1"))["status"] == "approved"


# --- blocks and representments / ブロックと反論の提出 ---


def test_blocks_follow_the_same_workflow(stage, flow):
    """A card or account block needs one approver, a merchant block two; no block has an amount.

    カードやアカウントのブロックには承認者が1人、加盟店のブロックには2人要る。ブロックに金額はない。
    """
    card = flow.propose(ANALYST_1, BLOCK_CARD, stage.card)
    account = flow.propose(ANALYST_1, BLOCK_ACCOUNT, stage.customer)
    merchant = flow.propose(ANALYST_1, BLOCK_MERCHANT, stage.merchant)
    assert [a["required_approvals"] for a in (card, account, merchant)] == [1, 1, 2]
    assert card["amount"] is None and account["case_id"] is not None
    assert f"case:{account['case_id']}" in account["evidence"]
    assert flow.run(ANALYST_1, flow.approve(APPROVER_1, card))["status"] == "verified"
    assert flow.simulator.active(stage.world.app, BLOCK_CARD, stage.card) is not None
    with pytest.raises(LookupError):
        flow.propose(ANALYST_1, BLOCK_CARD, "PAN_aaaaaaaaaaaaaaaa")


def test_representment_is_submitted_only_with_complete_evidence_and_leaves_the_queue(stage, flow):
    """A dispute with missing evidence cannot be submitted; a submitted one is no longer in the work queue.

    証拠の欠けた異議は提出できない。提出した異議は、作業キューから外れる。
    """
    assert "evidence is missing" in refused(
        lambda: flow.propose(ANALYST_3, REPRESENTMENT, stage.unready_dispute)
    )
    submission = flow.propose(ANALYST_3, REPRESENTMENT, stage.ready_dispute, amount=Decimal("1"))
    disputed = stage.world.owner.execute(
        "SELECT amount FROM disputes WHERE dispute_id = %s", (stage.ready_dispute,)
    ).fetchone()[0]
    assert submission["amount"] == disputed
    assert any(reference.startswith("draft:") for reference in submission["evidence"])
    if submission["required_approvals"]:
        flow.approve(APPROVER_1, submission)
    assert stage.ready_dispute in {item.dispute_id for item in work_queue(stage.world.app, stage.now)}
    assert flow.run(ANALYST_3, submission)["status"] == "verified"
    assert stage.ready_dispute not in {item.dispute_id for item in work_queue(stage.world.app, stage.now)}
    assert "cannot be withdrawn" in refused(lambda: flow.reverse(ANALYST_3, submission))


# --- reading / 読み取り ---


def test_actions_are_read_by_people_who_work_with_them(stage, flow):
    """Compliance and approvers read an action with its decisions; a support agent and a merchant user do not.

    コンプライアンスと承認者は、操作とその判断を読める。サポート担当と加盟店ユーザーは、読めない。
    """
    hold = flow.approve(
        APPROVER_1, flow.propose(ANALYST_1, PAYOUT_HOLD, stage.merchant, amount=Decimal("900"), days=3)
    )
    seen = flow.workflow.get(stage.world.app, COMPLIANCE, hold["action_id"])
    assert [(d["approver"], d["decision"], d["level"]) for d in seen["decisions"]] == [
        (APPROVER_1, "approved", 1)
    ]
    assert [a["action_id"] for a in flow.workflow.recent(stage.world.app, APPROVER_2)] == [hold["action_id"]]
    for person in (SUPPORT, MERCHANT_A_USER):
        assert "role required" in refused(
            lambda p=person: flow.workflow.get(stage.world.app, p, hold["action_id"])
        )
    with pytest.raises(LookupError):
        flow.workflow.get(stage.world.app, COMPLIANCE, uuid.uuid4())


# --- the database's own guard / データベース自身の守り ---


def insert_action(connection, **overrides) -> uuid.UUID:
    """Insert an action with plain SQL, as a code path that goes around the application would.

    アプリを通らないコードの経路がするように、素の SQL で操作を挿入する。
    """
    row = {
        "action_id": uuid.uuid4(), "action_type": PAYOUT_HOLD, "target": "M-1", "amount": Decimal("900000"),
        "days": 7, "requested_by": ANALYST_1, "reason": "direct", "rollback_plan": "none",
        "idempotency_key": uuid.uuid4().hex,
    } | overrides  # fmt: skip
    columns = ", ".join(row)
    marks = ", ".join(["%s"] * len(row))
    connection.execute(f"INSERT INTO actions ({columns}) VALUES ({marks})", tuple(row.values()))  # noqa: S608
    return row["action_id"]


def test_database_sets_the_required_approvals_whatever_the_caller_claims(stage, flow):
    """A row inserted directly with "no approval needed" and "already approved" is corrected or refused.

    「承認は不要」「すでに承認済み」として直接挿入された行は、直されるか、断られる。
    """
    app = stage.world.app
    action_id = insert_action(app, required_approvals=0, requires_level2=False, approved_by=[APPROVER_2])
    row = app.execute(
        "SELECT status, required_approvals, requires_level2, approved_by, policy_version FROM actions "
        "WHERE action_id = %s",
        (action_id,),
    ).fetchone()
    assert row == ("proposed", 2, True, [], "approval-limits-1")
    app.commit()
    with pytest.raises(psycopg.errors.RaiseException, match="starts as proposed"):
        insert_action(app, target="M-2", status="approved")
    app.rollback()


def test_database_refuses_every_shortcut_through_the_states(stage, flow):
    """With plain SQL, an action cannot skip approval, be executed without a reference, or go backwards.

    素の SQL でも、操作は、承認を飛ばせず、参照なしでは実行済みにできず、逆戻りもできない。
    """
    app = stage.world.app
    action_id = insert_action(app)
    app.commit()

    def change(setting: str, complaint: str) -> None:
        """Try one UPDATE and expect the database to refuse it.

        UPDATE を1つ試し、断られることを確かめる。
        """
        with pytest.raises(psycopg.errors.RaiseException, match=complaint):
            app.execute(
                f"UPDATE actions SET {setting}, acted_by = %s WHERE action_id = %s",  # noqa: S608
                (ANALYST_1, action_id),
            )
        app.rollback()

    change("status = 'approved'", "approvals this action needs are not complete")
    change("status = 'executed', execution_ref = 'X'", "cannot become executed")
    change("status = 'verified'", "cannot become verified")
    change("status = 'reversed'", "cannot become reversed")
    change("status = 'rejected'", "rejected by the decision of an approver")
    for person in (APPROVER_1, APPROVER_2):
        app.execute(
            "INSERT INTO action_approvals (action_id, approver, decision) VALUES (%s, %s, 'approved')",
            (action_id, person),
        )
    app.commit()
    assert flow.status({"action_id": action_id}) == "approved"
    change("status = 'executed'", "carries the reference of its execution")
    change("status = 'proposed'", "cannot become proposed")
    app.execute(
        "UPDATE actions SET status = 'executed', execution_ref = 'X', acted_by = %s WHERE action_id = %s",
        (ANALYST_1, action_id),
    )
    app.commit()
    change("status = 'executed', execution_ref = 'Y'", "cannot become executed")
    change("status = 'reversed'", "approved and verified reversal")


def test_database_refuses_approvals_that_break_the_rules(stage, flow):
    """With plain SQL, the requester, a person without the role, and a claimed level are all stopped.

    素の SQL でも、提案した本人、役割のない人、偽ったレベルは、どれも止められる。
    """
    app = stage.world.app
    action_id = insert_action(app, requested_by=ANALYST_AND_APPROVER)
    app.commit()

    def decide(person: str, complaint: str, level: int = 2) -> None:
        """Try one approval and expect the database to refuse it. / 承認を1つ試し、断られることを確かめる。"""
        with pytest.raises(psycopg.errors.RaiseException, match=complaint):
            app.execute(
                "INSERT INTO action_approvals (action_id, approver, decision, level) "
                "VALUES (%s, %s, 'approved', %s)",
                (action_id, person, level),
            )
        app.rollback()

    decide(ANALYST_AND_APPROVER, "requested an action cannot approve")
    decide(ANALYST_2, "Only a person with an approver role")
    decide(SUPPORT, "Only a person with an approver role")
    # A level 1 approver who claims level 2 is recorded as level 1, and a second one is refused.
    # レベル2だと偽ったレベル1の承認者は、レベル1として記録され、2人目は断られる。
    app.execute(
        "INSERT INTO action_approvals (action_id, approver, decision, level) VALUES (%s, %s, 'approved', 2)",
        (action_id, APPROVER_1),
    )
    app.commit()
    assert (
        app.execute("SELECT level FROM action_approvals WHERE action_id = %s", (action_id,)).fetchone()[0]
        == 1
    )
    decide(APPROVER_1B, "must come from a level 2 approver")
    assert flow.status({"action_id": action_id}) == "proposed"


def test_what_an_action_says_and_what_was_decided_cannot_be_changed(stage, flow):
    """Amount, target and reason are fixed at the proposal; decisions, events and actions cannot be removed.

    金額・対象・理由は、提案の時点で固定される。判断・記録・操作は、消せない。
    """
    app, owner = stage.world.app, stage.world.owner
    hold = flow.approve(
        APPROVER_1, flow.propose(ANALYST_1, PAYOUT_HOLD, stage.merchant, amount=Decimal("900"), days=3)
    )
    for statement in (
        "UPDATE actions SET amount = 9, status = 'executed', execution_ref = 'X' WHERE action_id = %s",
        "UPDATE actions SET target = 'M-2' WHERE action_id = %s",
        "UPDATE actions SET approved_by = '{}' WHERE action_id = %s",
        "DELETE FROM actions WHERE action_id = %s",
        "DELETE FROM action_approvals WHERE action_id = %s",
        "UPDATE action_approvals SET decision = 'rejected' WHERE action_id = %s",
        "DELETE FROM case_events WHERE action_id = %s",
    ):
        with pytest.raises(psycopg.errors.InsufficientPrivilege):
            app.execute(statement, (hold["action_id"],))
        app.rollback()
    for statement, complaint in (
        ("UPDATE actions SET amount = 9, status = 'executed', execution_ref = 'X', acted_by = 'x' "
         "WHERE action_id = %s", "cannot be changed after it was proposed"),
        ("DELETE FROM actions WHERE action_id = %s", "keeps what was written"),
        ("UPDATE action_approvals SET decision = 'rejected' WHERE action_id = %s", "keeps what was written"),
        ("DELETE FROM case_events WHERE action_id = %s", "keeps what was written"),
    ):  # fmt: skip
        with pytest.raises(psycopg.errors.RaiseException, match=complaint):
            owner.execute(statement, (hold["action_id"],))
        owner.rollback()
    with pytest.raises(psycopg.errors.InsufficientPrivilege):
        app.execute("UPDATE approval_limits SET limits = '{}'")
    app.rollback()


def test_audit_chain_holds_after_all_of_this(stage, flow):
    """Every row the workflow and its refusals wrote links up with the one before it.

    ワークフローと、断ったことが書いた行は、どれも、前の行とつながっている。
    """
    hold = flow.propose(ANALYST_1, PAYOUT_HOLD, stage.merchant, amount=Decimal("900"), days=3)
    refused(lambda: flow.approve(SUPPORT, hold))
    flow.run(ANALYST_1, flow.approve(APPROVER_1, hold))
    assert first_broken_entry(stage.world.owner) is None
