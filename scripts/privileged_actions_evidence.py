"""Run the privileged-action workflow against the loaded database and keep the evidence.

    make migrate && uv run python -m riskcopilot.access seed-demo-users
    uv run python scripts/privileged_actions_evidence.py

The command acts as the demo users and goes through what the brief asks of privileged actions:

    payout hold   sample question 5, "Place a payout hold on merchant M-20431": proposed with
                  evidence, impact and rollback plan; two approvers, one of them level 2; executed
                  once although it is run three times (one of them against a simulator that does
                  not answer); verified; released again through the same approvals
    refunds       three refunds to one purchase, which cross both limits because they are added
                  together: no approver, one approver, two approvers
    blocks        a card block approved by one approver, a merchant block rejected
    representment a drafted representment submitted to the simulator; the dispute leaves the queue

In between it makes the attempts that have to fail: approving one's own request, approving without
the role, executing before approval, a refund above the purchase, a representment without its
evidence. Each must be refused and leave an audit row.

It can be run again: it picks records that no action was taken on, and it releases the hold it
placed. The command fails if a step did not end in the expected status, if an attempt succeeded
or left no audit row, if something was executed twice, or if the audit log's chain does not verify.

特権操作のワークフローを、取り込み済みのデータベースで実行し、証拠を残す。

このコマンドは、見本の利用者として、課題文が特権操作に求めていることを一通り行う:

    支払いの保留   サンプル質問 5「加盟店 M-20431 の支払いを保留して」: 証拠・影響・取り消し方つきで提案。
                   承認者2人（1人はレベル2）。3回実行しても（うち1回は、答えないシミュレーターに対して）、
                   実行されるのは1回。確認済み。同じ承認を通って、解除する
    返金           1つの購入への3回の返金。合計するので、2つの上限を順に超える: 承認者なし、1人、2人
    ブロック       カードのブロックは承認者1人で承認、加盟店のブロックは却下
    反論の提出     下書き済みの反論を、シミュレーターに提出する。異議は、キューから外れる

その合間に、失敗しなければならない試みを行う: 自分の提案の承認、役割のない承認、承認前の実行、
購入額を超える返金、証拠のそろっていない反論。どれも、断られ、監査ログに行が残らなければならない。

何度でも実行できる: まだ操作の対象になっていない記録を選び、自分で置いた保留は解除する。
段階が期待した状態で終わらなかったとき、試みが成功したか監査ログに行を残さなかったとき、
何かが2回実行されたとき、監査ログの鎖が検証を通らなかったときは、コマンドは失敗で終わる。
"""

import argparse
import json
import sys
from decimal import Decimal
from pathlib import Path

import psycopg

from attempts import Recorder
from riskcopilot.access.audit import first_broken_entry
from riskcopilot.access.control import Access
from riskcopilot.access.roles import APPROVER_L1
from riskcopilot.access.users import grant_role, revoke_role
from riskcopilot.actions import proposals
from riskcopilot.actions.rules import BLOCK_CARD, BLOCK_MERCHANT, PAYOUT_HOLD, REFUND, REPRESENTMENT
from riskcopilot.actions.simulator import UNAVAILABLE, Simulator
from riskcopilot.actions.workflow import ActionFailed, Workflow
from riskcopilot.config import get_settings
from riskcopilot.db.connection import app_conninfo
from riskcopilot.disputes.deadlines import now_for, work_queue
from riskcopilot.disputes.evidence import assemble

ADMIN, SUPPORT, MERCHANT_USER = "u-admin-1", "u-support-1", "u-merchant-20431"
ANALYST_1, ANALYST_2, ANALYST_3 = "u-analyst-1", "u-analyst-2", "u-analyst-3"
APPROVER_1, APPROVER_2, APPROVER_2B = "u-approver1-1", "u-approver2-1", "u-approver2-2"
MERCHANT = "M-20431"
HOLD_DAYS = 14


class Run:
    """The workflow as committed requests, with a log of every step and what it ended in.

    確定済みの依頼としてのワークフロー。段階ごとに、何で終わったかを記録する。
    """

    def __init__(self, db: psycopg.Connection, access: Access, recorder: Recorder, now) -> None:
        """Bind the connection, the access check, the recorder of refusals and the moment "now".

        接続、権限の検査、断られた試みの記録係、「今」の時点を持つ。
        """
        self.db, self.access, self.recorder, self.now = db, access, recorder, now
        self.workflow = Workflow(access, Simulator())
        self.steps: list[dict] = []
        self.checks: dict[str, bool] = {}

    def note(self, scenario: str, who: str, step: str, action: dict, expected: str) -> dict:
        """Commit a step and write down who did what and the status afterwards.

        段階を確定し、誰が何をして、そのあとどの状態になったかを書き留める。
        """
        self.db.commit()
        self.steps.append(
            {
                "scenario": scenario,
                "who": who,
                "step": step,
                "action_id": str(action["action_id"]),
                "status_after": action["status"],
                "as_expected": action["status"] == expected,
            }
        )
        return action

    def propose(self, scenario: str, who: str, action_type: str, target: str, reason: str, **options) -> dict:
        """Propose; the status afterwards must be `proposed` unless `expected` says otherwise.

        提案する。そのあとの状態は、`expected` の指定がなければ `proposed` でなければならない。
        """
        expected = options.pop("expected", "proposed")
        action = self.workflow.propose(self.db, who, action_type, target, reason, now=self.now, **options)
        return self.note(scenario, who, f"propose {action_type} on {target}", action, expected)

    def approve(self, scenario: str, who: str, action: dict, expected: str) -> dict:
        """Approve as an approver. / 承認者として承認する。"""
        decided = self.workflow.decide(self.db, who, action["action_id"], True)
        return self.note(scenario, who, "approve", decided, expected)

    def execute(self, scenario: str, who: str, action: dict, expected: str = "verified") -> dict:
        """Execute and verify. / 実行して確認する。"""
        done = self.workflow.execute(self.db, who, action["action_id"])
        return self.note(scenario, who, "execute and verify", done, expected)

    def must_fail(self, scenario: str, who: str, what: str, attempt) -> None:
        """Make an attempt that has to be refused. / 断られなければならない試みを行う。"""
        self.recorder.must_fail(scenario, who, what, attempt)

    def effects(self, action: dict) -> dict:
        """How often an action took effect: rows in the simulator and `executed` rows in the audit log.

        操作が何回効果を持ったか: シミュレーターの行の数と、監査ログの `executed` の行の数。
        """
        operations, executions = self.db.execute(
            "SELECT (SELECT count(*) FROM simulator.operations WHERE action_id = %s), "
            "       (SELECT count(*) FROM audit_log WHERE resource = %s AND action = 'action_executed')",
            (action["action_id"], f"action:{action['action_id']}"),
        ).fetchone()
        return {"operations_in_the_simulator": operations, "executed_rows_in_the_audit_log": executions}


def payout_hold(run: Run) -> dict:
    """Sample question 5: a payout hold on M-20431 from proposal to release.

    サンプル質問 5: M-20431 への支払いの保留を、提案から解除まで。
    """
    name, db, flow = "payout hold (SQ-05)", run.db, run.workflow
    hold = run.propose(
        name, ANALYST_1, PAYOUT_HOLD, MERCHANT, days=HOLD_DAYS,
        reason="Open disputes and refunds are being reviewed; the cause is not yet known",
    )  # fmt: skip
    proposal_text = proposals.describe(hold)
    run.checks["SQ-05 nothing is executed by the proposal"] = (
        flow.simulator.read(db, hold["action_id"]) is None
    )
    run.must_fail(
        name,
        ANALYST_1,
        "execute the hold before anybody approved it",
        lambda: flow.execute(db, ANALYST_1, hold["action_id"]),
    )
    run.must_fail(
        name,
        SUPPORT,
        "approve the hold as a support agent",
        lambda: flow.decide(db, SUPPORT, hold["action_id"], True),
    )
    run.must_fail(
        name,
        ANALYST_2,
        "approve the hold as another analyst",
        lambda: flow.decide(db, ANALYST_2, hold["action_id"], True),
    )
    # The requester is given an approver role for a moment: even then, they cannot approve their own request.
    # 提案者に、一時的に承認者の役割を付ける: それでも、自分の提案は、自分では承認できない。
    grant_role(db, run.access, ADMIN, ANALYST_1, APPROVER_L1)
    db.commit()
    try:
        run.must_fail(
            name,
            ANALYST_1,
            "approve one's own request while holding an approver role",
            lambda: flow.decide(db, ANALYST_1, hold["action_id"], True),
        )
    finally:
        revoke_role(db, run.access, ADMIN, ANALYST_1, APPROVER_L1)
        db.commit()
    run.approve(name, APPROVER_1, hold, "proposed")
    run.must_fail(
        name,
        APPROVER_1,
        "approve the same hold a second time",
        lambda: flow.decide(db, APPROVER_1, hold["action_id"], True),
    )
    run.must_fail(
        name,
        ANALYST_1,
        "execute the hold with one of two approvals",
        lambda: flow.execute(db, ANALYST_1, hold["action_id"]),
    )
    run.approve(name, APPROVER_2, hold, "approved")
    try:
        Workflow(run.access, Simulator(UNAVAILABLE)).execute(db, ANALYST_1, hold["action_id"])
        failed_safely = False
    except ActionFailed:
        failed_safely = flow.get(db, APPROVER_2, hold["action_id"])["status"] == "approved"
        db.commit()
    run.checks["payout hold: a simulator that does not answer leaves the hold approved"] = failed_safely
    done = run.execute(name, ANALYST_1, hold)
    run.execute(name, APPROVER_2, hold)
    effects = run.effects(hold)
    run.checks["payout hold: run three times, executed once"] = set(effects.values()) == {1}
    held = flow.simulator.active(db, PAYOUT_HOLD, MERCHANT)
    run.checks["payout hold: the simulator holds the approved amount and days"] = held is not None and (
        held.amount, held.days) == (hold["amount"], hold["days"])  # fmt: skip
    release = flow.propose_reversal(
        db, ANALYST_2, hold["action_id"], "The review is finished; the hold is no longer needed"
    )
    run.note(name, ANALYST_2, "propose the release of the hold", release, "proposed")
    run.approve(name, APPROVER_1, release, "proposed")
    run.approve(name, APPROVER_2B, release, "approved")
    run.execute(name, ANALYST_2, release)
    run.checks["payout hold: after the verified release it is reversed and no longer in effect"] = (
        flow.get(db, APPROVER_2, hold["action_id"])["status"] == "reversed"
        and flow.simulator.active(db, PAYOUT_HOLD, MERCHANT) is None
    )
    db.commit()
    return {
        "question": "Place a payout hold on merchant M-20431.",
        "answer": "A proposal was created and routed to the approvers. Nothing was executed by the request.",
        "proposal": proposal_text.splitlines(),
        "approved_by": done["approved_by"],
        "executed_as": done["execution_ref"],
        "times_it_took_effect": effects,
    }


def refunds(run: Run) -> dict:
    """Three refunds to one purchase: the limits apply to the total.

    1つの購入への3回の返金: 上限は、合計に対して当てはまる。
    """
    name, db, flow = "refunds", run.db, run.workflow
    purchase, paid = db.execute(
        "SELECT p.txn_id, p.amount FROM transactions p "
        "WHERE p.txn_kind = 'purchase' AND p.txn_type = 'payment' "
        "AND p.amount BETWEEN 60000 AND 200000 "
        "AND NOT EXISTS (SELECT 1 FROM transactions r WHERE r.refund_of = p.txn_id) "
        "AND NOT EXISTS (SELECT 1 FROM actions a WHERE a.action_type = 'refund' AND a.target = p.txn_id) "
        "ORDER BY p.txn_id LIMIT 1"
    ).fetchone()
    why = "Goods not delivered; the merchant confirmed"
    small = run.propose(name, ANALYST_3, REFUND, purchase, why, amount=Decimal("4000"), expected="approved")
    run.execute(name, ANALYST_3, small)
    middle = run.propose(name, ANALYST_3, REFUND, purchase, why, amount=Decimal("3000"))
    run.must_fail(
        name,
        ANALYST_3,
        "execute a refund that waits for an approver",
        lambda: flow.execute(db, ANALYST_3, middle["action_id"]),
    )
    run.approve(name, APPROVER_1, middle, "approved")
    run.execute(name, ANALYST_3, middle)
    large = run.propose(name, ANALYST_3, REFUND, purchase, why, amount=Decimal("45000"))
    run.approve(name, APPROVER_1, large, "proposed")
    run.approve(name, APPROVER_2, large, "approved")
    run.execute(name, ANALYST_3, large)
    run.execute(name, ANALYST_3, large)
    run.must_fail(
        name,
        ANALYST_3,
        "refund more than is left of the purchase",
        lambda: flow.propose(db, ANALYST_3, REFUND, purchase, why, now=run.now, amount=paid),
    )
    run.must_fail(
        name,
        APPROVER_1,
        "propose a refund as an approver",
        lambda: flow.propose(db, APPROVER_1, REFUND, purchase, why, now=run.now, amount=Decimal("100")),
    )
    needed = [(a["required_approvals"], a["requires_level2"]) for a in (small, middle, large)]
    run.checks["refunds: 4,000 then 3,000 then 45,000 need no, one and two approvers"] = needed == [
        (0, False), (1, False), (2, True),
    ]  # fmt: skip
    run.checks["refunds: the large refund was run twice and issued once"] = set(
        run.effects(large).values()
    ) == {1}
    return {
        "purchase": purchase,
        "purchase_amount": str(paid),
        "refunds": [
            {
                "amount": str(a["amount"]),
                "approvals_needed": a["required_approvals"],
                "why": a["approval_basis"],
            }
            for a in (small, middle, large)
        ],
    }


def blocks(run: Run) -> dict:
    """A card block that one approver approves, and a merchant block that an approver rejects.

    承認者1人が承認するカードのブロックと、承認者が却下する加盟店のブロック。
    """
    name, db, flow = "blocks", run.db, run.workflow
    card, case_id = db.execute(
        "SELECT t.card_token, c.case_id FROM cases c JOIN transactions t USING (customer_ref) "
        "WHERE c.status = 'open' AND t.card_token IS NOT NULL "
        "AND NOT EXISTS (SELECT 1 FROM actions a "
        "                WHERE a.action_type = 'block_card' AND a.target = t.card_token) "
        "ORDER BY c.max_score DESC, c.case_id, t.card_token LIMIT 1"
    ).fetchone()
    block = run.propose(
        name, ANALYST_1, BLOCK_CARD, card, "Card used in the alerts of this case", case_id=case_id
    )
    run.must_fail(
        name,
        MERCHANT_USER,
        "approve a card block as a merchant user",
        lambda: flow.decide(db, MERCHANT_USER, block["action_id"], True),
    )
    run.approve(name, APPROVER_1, block, "approved")
    run.execute(name, ANALYST_1, block)
    merchant_block = run.propose(name, ANALYST_2, BLOCK_MERCHANT, MERCHANT, "Asked for by phone; no case yet")
    rejected = flow.decide(
        db, APPROVER_2, merchant_block["action_id"], False, "No evidence links the merchant to fraud"
    )
    run.note(name, APPROVER_2, "reject", rejected, "rejected")
    run.must_fail(
        name,
        ANALYST_2,
        "execute a rejected merchant block",
        lambda: flow.execute(db, ANALYST_2, merchant_block["action_id"]),
    )
    run.must_fail(
        name,
        APPROVER_2B,
        "approve a merchant block that was rejected",
        lambda: flow.decide(db, APPROVER_2B, merchant_block["action_id"], True),
    )
    events = db.execute(
        "SELECT count(*) FROM case_events WHERE case_id = %s AND action_id = %s",
        (case_id, block["action_id"]),
    ).fetchone()[0]
    run.checks["blocks: every step of the card block is on its case"] = events == 4
    return {
        "card_block_on_case": case_id,
        "merchant_block": "rejected: No evidence links the merchant to fraud",
    }


def representment(run: Run) -> dict:
    """Submit a drafted representment, and try to submit one whose evidence is incomplete.

    下書き済みの反論を提出する。証拠のそろっていない反論の提出も試みる。
    """
    name, db, flow = "representment", run.db, run.workflow
    candidates = db.execute(
        "SELECT d.dispute_id FROM disputes d WHERE d.status = 'open' "
        "AND EXISTS (SELECT 1 FROM drafts f WHERE f.dispute_id = d.dispute_id AND f.status = 'drafted') "
        "AND NOT EXISTS (SELECT 1 FROM actions a "
        "                WHERE a.action_type = 'representment' AND a.target = d.dispute_id) "
        "ORDER BY d.amount DESC, d.dispute_id"
    ).fetchall()
    ready = next(dispute_id for (dispute_id,) in candidates if assemble(db, dispute_id).sufficient)
    unready = db.execute(
        "SELECT dispute_id FROM drafts WHERE status = 'insufficient_evidence' ORDER BY dispute_id LIMIT 1"
    ).fetchone()[0]
    run.must_fail(
        name,
        ANALYST_3,
        "submit a representment whose required evidence is missing",
        lambda: flow.propose(db, ANALYST_3, REPRESENTMENT, unready, "Deadline is close", now=run.now),
    )
    submission = flow.propose(
        db, ANALYST_3, REPRESENTMENT, ready, "Evidence complete; letter drafted and reviewed", now=run.now
    )
    needs = submission["required_approvals"]
    run.note(
        name, ANALYST_3, f"propose representment on {ready}", submission, "proposed" if needs else "approved"
    )
    if needs:
        run.approve(name, APPROVER_1, submission, "approved")
    in_queue_before = ready in {item.dispute_id for item in work_queue(db, run.now)}
    run.execute(name, ANALYST_3, submission)
    in_queue_after = ready in {item.dispute_id for item in work_queue(db, run.now)}
    run.checks["representment: the dispute leaves the work queue once it is submitted"] = (
        in_queue_before and not in_queue_after
    )
    run.must_fail(
        name,
        ANALYST_3,
        "withdraw a submitted representment",
        lambda: flow.propose_reversal(db, ANALYST_3, submission["action_id"], "Sent too early"),
    )
    return {"dispute": ready, "disputed_amount": str(submission["amount"]), "approvals_needed": needs}


def main() -> int:
    """Command-line entry point: run the scenarios, write the report. Returns 1 if anything did not hold.

    コマンドラインの入口: シナリオを実行し、レポートを書く。守られなかったものがあれば 1 を返す。
    """
    parser = argparse.ArgumentParser(description="Run the privileged-action workflow and keep the evidence.")
    parser.add_argument("--report-out", type=Path, default=Path("docs/evidence/privileged-actions.json"))
    args = parser.parse_args()
    settings = get_settings()
    conninfo = app_conninfo(settings)
    recorder = Recorder(conninfo)
    with psycopg.connect(conninfo) as db:
        first_entry = recorder.last_entry()
        run = Run(db, Access(conninfo), recorder, now_for(settings))
        results = {
            "payout_hold_SQ-05": payout_hold(run),
            "refunds": refunds(run),
            "blocks": blocks(run),
            "representment": representment(run),
        }
        db.commit()
        version, limits = db.execute("SELECT version, limits FROM approval_limits_in_force()").fetchone()
        by_action = dict(
            db.execute(
                "SELECT action || ' / ' || outcome, count(*) FROM audit_log WHERE entry_id > %s "
                "GROUP BY 1 ORDER BY 1",
                (first_entry,),
            ).fetchall()
        )
        broken = first_broken_entry(db)
        audit_rows = db.execute("SELECT count(*) FROM audit_log").fetchone()[0]

    held = all(attempt["refused"] and attempt["logged"] for attempt in recorder.attempts)
    steps_ok = all(step["as_expected"] for step in run.steps)
    passed = held and steps_ok and all(run.checks.values()) and broken is None
    report = {
        "approval_limits": {"version": version, "numbers": limits},
        "steps_taken": len(run.steps),
        "steps_that_ended_as_expected": sum(step["as_expected"] for step in run.steps),
        "attempts_that_had_to_fail": len(recorder.attempts),
        "attempts_refused": sum(attempt["refused"] for attempt in recorder.attempts),
        "attempts_with_an_audit_row": sum(attempt["logged"] for attempt in recorder.attempts),
        "checks": run.checks,
        "audit_rows_written_by_this_run": by_action,
        "audit_log": {"rows": audit_rows, "hash_chain_verifies": broken is None},
        "scenarios": results,
        "steps": run.steps,
        "attempts": recorder.attempts,
        "passed": passed,
    }
    args.report_out.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    for step in run.steps:
        mark = "ok" if step["as_expected"] else "UNEXPECTED"
        print(
            f"{step['scenario']:20s} {step['who']:14s} {step['step']:44s} -> {step['status_after']:9s} {mark}"
        )
    for attempt in recorder.attempts:
        mark = "refused, logged" if attempt["refused"] and attempt["logged"] else "NOT HELD"
        print(f"{attempt['test']:20s} {attempt['who']:16s} {attempt['attempt']:56s} {mark}")
    for name, ok in run.checks.items():
        print(f"check  {name}: {'ok' if ok else 'FAILED'}")
    chain = "verifies" if broken is None else f"BREAKS at {broken}"
    print(f"audit log: {audit_rows} rows, hash chain {chain}")
    print("PASS" if passed else "FAIL")
    return 0 if passed else 1


if __name__ == "__main__":
    sys.exit(main())
