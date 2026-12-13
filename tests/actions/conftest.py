"""Shared by the privileged-action tests: the people, the records to act on, and a workflow that
commits after every step.

In the application every step of an action is a request of its own, in a transaction of its own.
The tests do the same: each step is committed. What a test created is removed afterwards.

特権操作のテストで共有するもの: 登場人物、操作の対象になる記録、そして、段階ごとに確定するワークフロー。

アプリでは、操作のどの段階も、それぞれ別の依頼で、別のトランザクションになる。テストも同じにする:
段階ごとに確定する。テストが作ったものは、あとで消す。
"""

from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal

import psycopg
import pytest

from riskcopilot.access.roles import APPROVER_L1, APPROVER_L2, FRAUD_ANALYST
from riskcopilot.access.users import create_user, grant_role
from riskcopilot.actions.simulator import Simulator
from riskcopilot.actions.workflow import Workflow
from riskcopilot.disputes.evidence import assemble
from tests.access.conftest import ADMIN, World, audit_of, db, world  # noqa: F401

# A fraud analyst who is also a level 2 approver, and a second level 1 approver.
# 承認者レベル2でもある不正アナリストと、2人目の承認者レベル1。
ANALYST_AND_APPROVER = "u-test-fraud-approver"
APPROVER_1B = "u-test-approver1-b"


@dataclass
class Stage:
    """The world of the access tests plus the records the actions are aimed at.

    アクセス制御のテストの舞台に、操作の対象になる記録を足したもの。
    """

    world: World
    now: datetime
    merchant: str
    other_merchant: str
    purchase: str
    purchase_amount: Decimal
    refunded_purchase: str
    card: str
    customer: str
    ready_dispute: str
    unready_dispute: str


@pytest.fixture(scope="module")
def stage(world):  # noqa: F811
    """The loaded data with two more people, and records picked for each kind of action.

    取り込んだデータに、人を2人足し、操作の種類ごとに対象の記録を選んだもの。
    """
    owner, app = world.owner, world.app
    create_user(app, world.access, ADMIN, ANALYST_AND_APPROVER, "Fraud analyst and approver")
    grant_role(app, world.access, ADMIN, ANALYST_AND_APPROVER, FRAUD_ANALYST)
    grant_role(app, world.access, ADMIN, ANALYST_AND_APPROVER, APPROVER_L2)
    create_user(app, world.access, ADMIN, APPROVER_1B, "Approver level 1 (second)")
    grant_role(app, world.access, ADMIN, APPROVER_1B, APPROVER_L1)
    app.commit()
    now = owner.execute("SELECT max(occurred_at) FROM transactions").fetchone()[0]
    # A large purchase nobody refunded, and a purchase that was refunded before.
    # まだ誰も返金していない高額の購入と、すでに返金のある購入。
    purchase, purchase_amount = owner.execute(
        "SELECT txn_id, amount FROM transactions p WHERE txn_kind = 'purchase' AND amount > 80000 "
        "AND NOT EXISTS (SELECT 1 FROM transactions r WHERE r.refund_of = p.txn_id) ORDER BY txn_id LIMIT 1"
    ).fetchone()
    refunded_purchase = owner.execute(
        "SELECT refund_of FROM transactions WHERE txn_kind = 'refund' ORDER BY txn_id LIMIT 1"
    ).fetchone()[0]
    customer = owner.execute(
        "SELECT customer_ref FROM cases WHERE status = 'open' ORDER BY case_id LIMIT 1"
    ).fetchone()[0]
    ready = unready = None
    for (dispute_id,) in owner.execute(
        "SELECT DISTINCT d.dispute_id FROM disputes d JOIN documents e ON e.dispute_id = d.dispute_id "
        "WHERE d.status = 'open' AND e.kind = 'evidence' ORDER BY 1"
    ).fetchall():
        if assemble(owner, dispute_id).sufficient:
            ready = ready or dispute_id
        else:
            unready = unready or dispute_id
    owner.execute(
        "INSERT INTO drafts (dispute_id, status, letter) VALUES (%s, 'drafted', 'A drafted letter.')",
        (ready,),
    )
    owner.commit()
    return Stage(
        world, now, world.merchant_a, world.merchant_b, purchase, purchase_amount, refunded_purchase,
        world.card_token, customer, ready, unready,
    )  # fmt: skip


class Flow:
    """The workflow as a sequence of committed requests, with shorter calls for the tests.

    確定済みの依頼の並びとしてのワークフロー。テストのために、呼び出しを短くしてある。
    """

    def __init__(self, stage: Stage, simulator: Simulator | None = None) -> None:
        """Bind the stage and a simulator (a healthy one unless given). / 舞台とシミュレーターを持つ。"""
        self.stage = stage
        self.app = stage.world.app
        self.simulator = simulator or Simulator()
        self.workflow = Workflow(stage.world.access, self.simulator)

    def propose(self, user: str, action_type: str, target: str, **options) -> dict:
        """Propose and commit. / 提案して、確定する。"""
        reason = options.pop("reason", "Linked to the case under investigation")
        action = self.workflow.propose(
            self.app, user, action_type, target, reason, now=self.stage.now, **options
        )
        self.app.commit()
        return action

    def reverse(self, user: str, action: dict, **options) -> dict:
        """Propose a reversal and commit. / 取り消しを提案して、確定する。"""
        reversal = self.workflow.propose_reversal(
            self.app, user, action["action_id"], options.pop("reason", "Requested in error"), **options
        )
        self.app.commit()
        return reversal

    def approve(self, user: str, action: dict) -> dict:
        """Approve and commit. / 承認して、確定する。"""
        decided = self.workflow.decide(self.app, user, action["action_id"], True)
        self.app.commit()
        return decided

    def reject(self, user: str, action: dict, comment: str = "The evidence does not support it") -> dict:
        """Reject and commit. / 却下して、確定する。"""
        decided = self.workflow.decide(self.app, user, action["action_id"], False, comment)
        self.app.commit()
        return decided

    def run(self, user: str, action: dict, fault: str | None = None) -> dict:
        """Execute and verify with a healthy or a misbehaving simulator, and commit.

        正常な、または誤動作するシミュレーターで実行・確認し、確定する。
        """
        workflow = Workflow(self.stage.world.access, Simulator(fault)) if fault else self.workflow
        done = workflow.execute(self.app, user, action["action_id"])
        self.app.commit()
        return done

    def status(self, action: dict) -> str:
        """The committed status of an action, read on a fresh connection.

        操作の確定済みの状態。新しい接続で読む。
        """
        with psycopg.connect(self.stage.world.conninfo) as fresh:
            return fresh.execute(
                "SELECT status FROM actions WHERE action_id = %s", (action["action_id"],)
            ).fetchone()[0]

    def audit(self, action: dict) -> list[tuple[str, str, str]]:
        """The committed audit rows about an action as (actor, action, outcome), oldest first.

        ある操作についての、確定済みの監査ログの行。（誰が、何を、結果）を、古い順に返す。
        """
        with psycopg.connect(self.stage.world.conninfo) as fresh:
            return fresh.execute(
                "SELECT actor, action, outcome FROM audit_log WHERE resource = %s ORDER BY entry_id",
                (f"action:{action['action_id']}",),
            ).fetchall()


@pytest.fixture
def flow(stage):
    """A `Flow`; the actions a test created are removed afterwards (the audit rows stay).

    `Flow`。テストが作った操作は、あとで消す（監査ログの行は残る）。
    """
    yield Flow(stage)
    owner = stage.world.owner
    stage.world.app.rollback()
    owner.rollback()
    # Only a superuser can switch the triggers off that keep these tables from being emptied.
    # これらの表を空にさせない trigger を止められるのは、スーパーユーザーだけ。
    owner.execute("SET session_replication_role = replica")
    owner.execute("TRUNCATE simulator.operations, case_events, action_approvals, actions")
    owner.execute("SET session_replication_role = DEFAULT")
    owner.commit()
