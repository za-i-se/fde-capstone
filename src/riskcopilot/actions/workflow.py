"""The approval workflow of privileged actions: propose, approve or reject, execute, verify, reverse.

    propose --> proposed --approve (as many as needed)--> approved --execute--> executed --verify--> verified
                   |                                                                                 |
                   +--reject--> rejected                        a verified reversal turns it into reversed

Who does what:

    this module    checks the person's role for the step (through `Access`), builds the proposal,
                   talks to the simulator, and turns a refusal into an answer and an audit row
    the database   decides everything else (migration 0011): how many approvers, who may not
                   approve, the order of the steps, that nothing changes afterwards; and it writes
                   the audit row and the case event of every step that happens

So a rule is written once, in the place that cannot be gone around. When the database refuses a
step, its sentence is what the person is told, and the attempt is recorded as denied.

Each call is one request and belongs in one transaction; the caller commits. A refused call rolls
the transaction back before the refusal is recorded (see `Access.deny`).

特権操作の承認ワークフロー: 提案、承認か却下、実行、確認、取り消し。

誰が何をするか:

    このモジュール   その段階に必要な役割を確かめ（`Access` を通す）、提案を組み立て、シミュレーターと
                     やり取りし、断られたことを、本人への答えと監査ログの行に直す
    データベース     そのほかのすべてを決める（migration 0011）: 承認者が何人要るか、誰が承認できないか、
                     段階の順番、あとから何も変わらないこと。そして、起きた段階すべてについて、
                     監査ログの行とケースの記録を書く

だから、決まりは1回だけ、避けて通れない場所に書いてある。データベースが段階を断ったときは、その文をそのまま
本人に伝え、試みを「断った」として記録する。

呼び出し1回が、依頼1件で、トランザクション1つに入る。確定するのは呼ぶ側。断られた呼び出しは、
断ったことを記録する前に、トランザクションを取り消す（`Access.deny` を参照）。
"""

import uuid
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import datetime
from decimal import Decimal

import psycopg
from psycopg.rows import dict_row
from psycopg.types.json import Jsonb

from riskcopilot.access import audit
from riskcopilot.access.control import Access
from riskcopilot.access.roles import APPROVE_SINGLE, READ_ACTIONS
from riskcopilot.actions import proposals
from riskcopilot.actions.rules import (
    ACTION_TYPES,
    APPROVED,
    EXECUTED,
    PAYOUT_HOLD,
    PROPOSE_PERMISSION,
    PROPOSED,
    REPRESENTMENT,
    REVERSAL_EFFECT,
    REVERSAL_ROLLBACK_PLAN,
    REVERSED,
    ROLLBACK_PLAN,
    VERIFIED,
    limits_in_force,
)
from riskcopilot.actions.simulator import ACTIVE, UNDONE, Simulator, SimulatorUnavailable
from riskcopilot.disputes.evidence import assemble
from riskcopilot.protection.text import remaining_shapes

DECIDE, EXECUTE = "decide_action", "execute_action"
_PLAIN = "SELECT * FROM actions WHERE action_id = %s"
_LOCKED = _PLAIN + " FOR UPDATE"
_INSERT = """
INSERT INTO actions (action_id, action_type, target, amount, days, reverses, requested_by, reason,
                     evidence, impact, rollback_plan, idempotency_key, case_id)
VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
"""


class ActionFailed(Exception):
    """A step could not be carried out for a technical reason. The action keeps its status; try again.

    技術的な理由で、段階を実行できなかった。操作の状態は変わっていない。やり直せる。
    """

    def __init__(self, reason: str) -> None:
        """Keep the reason. / 理由を持つ。"""
        super().__init__(reason)
        self.reason = reason


@dataclass(frozen=True)
class Workflow:
    """The steps of a privileged action, bound to the access check and to the simulator.

    特権操作の各段階。権限の検査と、シミュレーターを持つ。
    """

    access: Access
    simulator: Simulator

    # --- propose / 提案 ---

    def propose(
        self,
        connection: psycopg.Connection,
        user_id: str,
        action_type: str,
        target: str,
        reason: str,
        *,
        now: datetime,
        amount: Decimal | None = None,
        days: int | None = None,
        evidence: Iterable[str] = (),
        case_id: int | None = None,
        idempotency_key: str | None = None,
        dry_run: bool = False,
    ) -> dict:
        """Propose a privileged action. Nothing is executed; the action waits for its approvals.

        In: a connection (the caller commits), who proposes, the type and target, the reason, the
        moment to treat as now; for a hold or a refund the amount, for a hold the days; references
        to evidence, a case, and a key that makes a repeated request return the first answer.
        Out: the action with its evidence, impact, rollback plan and the approvals it needs.
        Raises `AccessDenied` when the role is missing or a rule refuses the request (recorded),
        and `LookupError` when the target does not exist.

        A payout hold without an amount holds what the merchant is owed now; without days, the
        longest time one approver may approve.

        特権操作を提案する。何も実行されない。操作は、承認を待つ。

        入力: 接続（確定は呼ぶ側）、提案する人、種類と対象、理由、「今」として扱う時点。保留と返金では金額、
        保留では日数。証拠への参照、ケース、そして、同じ依頼が繰り返されたときに最初の答えを返すためのキー。
        出力: 操作。証拠、影響、取り消し方、必要な承認つき。
        役割がない、または決まりが依頼を断ったときは `AccessDenied`（記録される）。
        対象がなければ `LookupError`。

        金額のない保留は、いま加盟店に支払われる予定の金額を止める。日数がなければ、承認者1人で承認できる
        最長の日数にする。

        With `dry_run` nothing is stored: the proposal is written, judged by the database and
        taken back, and what it would have looked like is returned (see `preview`).
        `dry_run` を付けると、何も保存しない: 提案を書き、データベースに判断させ、取り消して、
        「提案していたらどうなっていたか」を返す（`preview` を参照）。
        """
        if action_type not in ACTION_TYPES:
            raise ValueError(f"unknown action type {action_type!r}")
        permission, resource = PROPOSE_PERMISSION[action_type], f"{action_type}:{target}"
        self.access.require(connection, user_id, permission, resource)
        key = idempotency_key or uuid.uuid4().hex
        earlier = None if dry_run else self._by_key(connection, key)
        if earlier is not None:
            return self._same_request(connection, user_id, earlier, action_type, target, None, permission)
        reason = self._clean_reason(connection, user_id, permission, resource, reason)
        proposals.check_target(connection, action_type, target)
        if (amount is not None and amount <= 0) or (days is not None and days <= 0):
            why = "The amount and the number of days must be more than zero."
            self.access.deny(connection, user_id, permission, resource, why)
        if action_type == PAYOUT_HOLD:
            days = days or limits_in_force(connection)[1]["payout_hold_one_approver_days"]
            if amount is None:
                amount = self.simulator.pending_settlement(connection, target, now)
            if amount <= 0:
                why = "Nothing is waiting to be paid out to this merchant."
                self.access.deny(connection, user_id, permission, resource, why)
        if action_type == REPRESENTMENT:
            self._ready_to_submit(connection, user_id, permission, resource, target)
        case_id = case_id if case_id is not None else proposals.case_of(connection, action_type, target)
        if case_id is not None and not proposals.reference_exists(connection, f"case:{case_id}"):
            raise LookupError(f"no case {case_id}")
        try:
            references = proposals.evidence_for(connection, action_type, target, evidence, case_id)
        except ValueError as unknown:
            self.access.deny(connection, user_id, permission, resource, str(unknown))
        impact = proposals.impact_of(connection, self.simulator, action_type, target, amount, days, now)
        values = (
            uuid.uuid4(), action_type, target, amount, days, None, user_id, reason, Jsonb(references),
            Jsonb(impact), ROLLBACK_PLAN[action_type], key, case_id,
        )  # fmt: skip
        stored = self._store(connection, user_id, permission, resource, values, dry_run)
        if stored is None:
            earlier = self._by_key(connection, key)
            return self._same_request(connection, user_id, earlier, action_type, target, None, permission)
        return stored

    def preview(
        self,
        connection: psycopg.Connection,
        user_id: str,
        action_type: str,
        target: str,
        reason: str,
        **options,
    ) -> dict:
        """What a proposal would look like, without creating it: the copilot's "draft of a proposal".

        The proposal goes through everything a real one does (the role check, the evidence, the
        database's rules and its count of approvals) inside a part of the transaction that is
        always rolled back. So the preview cannot disagree with what `propose` would do, and it
        leaves nothing behind: no action, no audit row of a proposal, no case event. A refusal is
        recorded like any other. Out: the action with `action_id` None and status "not_created".

        提案していたらどうなるかを、作らずに返す: コパイロットの「提案の下書き」。

        提案は、本物と同じものをすべて通る（役割の検査、証拠、データベースの決まりと、承認の数）。ただし、
        必ず取り消されるトランザクションの一部の中で行う。だから、下書きは `propose` の結果と食い違わず、
        あとに何も残さない: 操作も、提案の監査ログの行も、ケースの記録も。
        断ったことは、ほかと同じく記録される。
        出力: 操作。`action_id` は None、状態は "not_created"。
        """
        return self.propose(connection, user_id, action_type, target, reason, dry_run=True, **options)

    def propose_reversal(
        self,
        connection: psycopg.Connection,
        user_id: str,
        action_id: uuid.UUID | str,
        reason: str,
        *,
        idempotency_key: str | None = None,
    ) -> dict:
        """Propose to take back an executed action: release the hold, recover the refund, lift the block.

        The reversal is a privileged action of its own. It copies the type, target and amount of
        the action it reverses and needs the same approvals. When it is verified, the first action
        becomes `reversed`.

        実行済みの操作を元に戻すことを提案する: 保留の解除、返金の取り戻し、ブロックの解除。
        取り消しは、それ自体が特権操作。元の操作の種類・対象・金額を写し、同じ承認を必要とする。
        取り消しが確認済みになると、元の操作は `reversed` になる。
        """
        original = self._load(connection, action_id)
        action_type, target = original["action_type"], original["target"]
        permission, resource = PROPOSE_PERMISSION[action_type], f"action:{original['action_id']}"
        self.access.require(connection, user_id, permission, resource)
        key = idempotency_key or uuid.uuid4().hex
        earlier = self._by_key(connection, key)
        if earlier is not None:
            return self._same_request(
                connection, user_id, earlier, action_type, target, original["action_id"], permission
            )
        reason = self._clean_reason(connection, user_id, permission, resource, reason)
        references = [f"action:{original['action_id']}", *original["evidence"]]
        impact = {
            "reverses": str(original["action_id"]),
            "amount": None if original["amount"] is None else str(original["amount"]),
            "effect_of_reversal": REVERSAL_EFFECT.get(action_type, ""),
        }
        values = (
            uuid.uuid4(), action_type, target, original["amount"], original["days"], original["action_id"],
            user_id, reason, Jsonb(references), Jsonb(impact), REVERSAL_ROLLBACK_PLAN, key,
            original["case_id"],
        )  # fmt: skip
        stored = self._store(connection, user_id, permission, resource, values)
        if stored is None:
            earlier = self._by_key(connection, key)
            return self._same_request(
                connection, user_id, earlier, action_type, target, original["action_id"], permission
            )
        return stored

    # --- decide / 承認と却下 ---

    def decide(
        self,
        connection: psycopg.Connection,
        user_id: str,
        action_id: uuid.UUID | str,
        approve: bool,
        comment: str = "",
    ) -> dict:
        """Approve or reject a proposed action as an approver.

        In: a connection (the caller commits), the approver, the action, the decision, a comment
        (required for a rejection). Out: the action afterwards; it is `approved` once the
        approvals it needs are complete, and stays `proposed` until then.
        Raises `AccessDenied` (recorded) when the person holds no approver role, requested the
        action themselves, has decided already, or the action is not waiting for a decision.

        承認者として、提案された操作を承認する。または、却下する。

        出力: そのあとの操作。必要な承認がそろえば `approved` になり、それまでは `proposed` のまま。
        承認者の役割がない、自分で提案した、すでに判断した、操作が判断を待っていない、のどれかなら
        `AccessDenied`（記録される）。
        """
        action = self._load(connection, action_id)
        resource = f"action:{action['action_id']}"
        self.access.require(connection, user_id, APPROVE_SINGLE, resource)
        comment = comment.strip()
        if not approve and not comment:
            self.access.deny(connection, user_id, DECIDE, resource, "A rejection needs a reason.")
        if remaining_shapes(comment):
            why = "Write the comment without personal or card data."
            self.access.deny(connection, user_id, DECIDE, resource, why)
        try:
            connection.execute(
                "INSERT INTO action_approvals (action_id, approver, decision, comment) "
                "VALUES (%s, %s, %s, %s)",
                (action["action_id"], user_id, "approved" if approve else "rejected", comment),
            )
        except psycopg.errors.RaiseException as refused:
            self.access.deny(connection, user_id, DECIDE, resource, refused.diag.message_primary)
        except psycopg.errors.UniqueViolation:
            why = "This person has already decided on this action."
            self.access.deny(connection, user_id, DECIDE, resource, why)
        return self._load(connection, action["action_id"])

    # --- execute and verify / 実行と確認 ---

    def execute(self, connection: psycopg.Connection, user_id: str, action_id: uuid.UUID | str) -> dict:
        """Execute an approved action in the simulator and verify the result. Safe to call again.

        In: a connection (the caller commits), who runs it, the action. Out: the action afterwards,
        with `verification_problems`: empty when the result matched and the action is `verified`;
        otherwise what did not match, and the action stays `executed` for a person to look at.

        An action that was executed already is not executed again: the call returns it as it is.
        Raises `AccessDenied` (recorded) when the action is not approved, and `ActionFailed` when
        the simulator did not answer; the action then stays `approved` and the call can be repeated.

        承認済みの操作を、シミュレーターで実行し、結果を確認する。もう一度呼んでも安全。

        出力: そのあとの操作と、`verification_problems`: 結果が合っていれば空で、操作は `verified`。
        合わなければ、合わなかった点が入り、操作は `executed` のまま残る（人が確かめる）。

        すでに実行された操作は、もう一度は実行しない: そのままの操作を返す。
        承認済みでなければ `AccessDenied`（記録される）。シミュレーターが答えなければ `ActionFailed`:
        操作は `approved` のまま残り、呼び直せる。
        """
        action = self._load(connection, action_id, lock=True)
        resource = f"action:{action['action_id']}"
        actor = self.access.actor(connection, user_id)
        if not (actor.may(PROPOSE_PERMISSION[action["action_type"]]) or actor.may(APPROVE_SINGLE)):
            self.access.deny(connection, user_id, EXECUTE, resource, "The role required for this is missing.")
        if action["status"] in (VERIFIED, REVERSED):
            detail = {"effect": "none", "status": action["status"]}
            audit.append(connection, user_id, "action_execution_repeated", resource=resource, detail=detail)
            return action | {"verification_problems": []}
        if action["status"] not in (APPROVED, EXECUTED):
            why = f"The action is {action['status']}; only an approved action can be executed."
            self.access.deny(connection, user_id, EXECUTE, resource, why)
        if action["status"] == APPROVED:
            try:
                if action["reverses"] is None:
                    operation = self.simulator.apply(
                        connection, action["action_id"], action["action_type"], action["target"],
                        action["amount"], action["days"],
                    )  # fmt: skip
                else:
                    operation = self.simulator.undo(connection, action["action_id"], action["reverses"])
            except SimulatorUnavailable as down:
                connection.rollback()
                audit.append_committed(
                    self.access.audit_conninfo, user_id, "action_execution", audit.FAILED,
                    resource=resource, detail={"why": str(down)},
                )  # fmt: skip
                raise ActionFailed(str(down)) from down
            # The one statement that makes an action executed. It changes a row only while the
            # row is still approved, so it can happen once.
            # 操作を「実行済み」にする、ただ1つの文。行がまだ「承認済み」のときにだけ行を変えるので、
            # 1回しか起きない。
            connection.execute(
                "UPDATE actions SET status = 'executed', execution_ref = %s, acted_by = %s "
                "WHERE action_id = %s AND status = 'approved'",
                (operation.reference, user_id, action["action_id"]),
            )
        problems = self._differences(connection, action)
        if problems:
            detail = {"why": " ".join(problems)}
            audit.append(
                connection, user_id, "action_verification", audit.FAILED, resource=resource, detail=detail
            )
        else:
            connection.execute(
                "UPDATE actions SET status = 'verified', acted_by = %s "
                "WHERE action_id = %s AND status = 'executed'",
                (user_id, action["action_id"]),
            )
        return self._load(connection, action["action_id"]) | {"verification_problems": problems}

    def _differences(self, connection: psycopg.Connection, action: dict) -> list[str]:
        """Read the result back from the simulator and say how it differs from what was approved.

        Out: one sentence per difference; an empty list when the result is what was approved.

        シミュレーターから結果を読み戻し、承認された内容とどこが違うかを述べる。
        出力: 違い1つにつき1文。承認された内容どおりなら、空のリスト。
        """
        seen = self.simulator.read(connection, action["action_id"])
        if seen is None:
            return ["The payment system holds no record of this action."]
        problems = []
        if seen.target != action["target"]:
            problems.append(f"It acted on {seen.target}, not on {action['target']}.")
        if action["reverses"] is not None:
            # A reversal takes back what was applied, whatever amount that was: the check is that
            # the earlier operation is no longer in effect.
            # 取り消しは、実行されたものを、その金額がいくらであっても元に戻す: 確かめるのは、
            # 以前の操作がもう効いていないこと。
            original = self.simulator.read(connection, action["reverses"])
            if seen.operation != f"undo_{action['action_type']}" or seen.undoes != action["reverses"]:
                problems.append(f"It carried out {seen.operation}, not the reversal that was approved.")
            if original is None or original.state != UNDONE:
                problems.append("The operation that was to be taken back is still in effect.")
            return problems
        if seen.operation != action["action_type"]:
            problems.append(f"It carried out {seen.operation}, not {action['action_type']}.")
        if seen.amount != action["amount"]:
            problems.append(f"The amount is {seen.amount}, not {action['amount']}.")
        if seen.days != action["days"]:
            problems.append(f"The length is {seen.days} days, not {action['days']}.")
        if seen.state != ACTIVE:
            problems.append("The operation is not in effect.")
        return problems

    # --- reading / 読み取り ---

    def get(self, connection: psycopg.Connection, user_id: str, action_id: uuid.UUID | str) -> dict:
        """One action with the decisions made on it, for a person who may read actions.

        操作1件と、それに対する判断。操作を読んでよい人にだけ返す。
        """
        self.access.require(connection, user_id, READ_ACTIONS, f"action:{action_id}")
        action = self._load(connection, action_id)
        with connection.cursor(row_factory=dict_row) as cursor:
            action["decisions"] = cursor.execute(
                "SELECT approver, decision, level, comment, decided_at FROM action_approvals "
                "WHERE action_id = %s ORDER BY decided_at, approver",
                (action["action_id"],),
            ).fetchall()
        return action

    def waiting_for(self, connection: psycopg.Connection, user_id: str) -> list[dict]:
        """The approval queue of one approver: proposed actions this person could decide on, oldest first.

        Left out: what the person requested themselves, what they have decided already, and
        high-impact actions that only wait for a level 2 approver when the person is level 1.

        承認者1人の承認キュー: この人が判断できる、提案中の操作。古い順。
        除くもの: 自分で提案したもの、すでに判断したもの、そして、本人がレベル1のときは、
        レベル2の承認者だけを待っている影響の大きい操作。
        """
        self.access.require(connection, user_id, APPROVE_SINGLE, "actions:waiting")
        with connection.cursor(row_factory=dict_row) as cursor:
            return cursor.execute(
                "SELECT a.* FROM actions a WHERE a.status = %s AND a.requested_by <> %s "
                "AND NOT EXISTS (SELECT 1 FROM action_approvals d "
                "                WHERE d.action_id = a.action_id AND d.approver = %s) "
                "AND (NOT a.requires_level2 "
                "     OR EXISTS (SELECT 1 FROM user_roles r WHERE r.user_id = %s AND r.role = 'approver_l2') "
                "     OR NOT EXISTS (SELECT 1 FROM action_approvals d WHERE d.action_id = a.action_id "
                "                    AND d.decision = 'approved' AND d.level = 1)) "
                "ORDER BY a.proposed_at, a.action_id",
                (PROPOSED, user_id, user_id, user_id),
            ).fetchall()

    def recent(
        self,
        connection: psycopg.Connection,
        user_id: str,
        limit: int = 20,
        *,
        status: str | None = None,
        action_type: str | None = None,
    ) -> list[dict]:
        """The latest actions, newest first, for a person who may read actions.

        With `status` or `action_type`, only the actions in that status or of that type.

        新しい順の、最近の操作。操作を読んでよい人にだけ返す。
        `status` や `action_type` を付けると、その状態・その種類の操作だけ。
        """
        self.access.require(connection, user_id, READ_ACTIONS, "actions:recent")
        with connection.cursor(row_factory=dict_row) as cursor:
            return cursor.execute(
                "SELECT * FROM actions WHERE (%(status)s::text IS NULL OR status = %(status)s) "
                "AND (%(type)s::text IS NULL OR action_type = %(type)s) "
                "ORDER BY proposed_at DESC, action_id LIMIT %(limit)s",
                {"status": status, "type": action_type, "limit": limit},
            ).fetchall()

    # --- helpers / 補助 ---

    @staticmethod
    def _load(connection: psycopg.Connection, action_id: uuid.UUID | str, lock: bool = False) -> dict:
        """Read one action, optionally locking its row until the transaction ends. Unknown ID: `LookupError`.

        操作を1件読む。必要なら、トランザクションが終わるまで行をロックする。知らない ID には `LookupError`。
        """
        try:
            action_id = uuid.UUID(str(action_id))
        except ValueError:
            raise LookupError(f"no action {action_id}") from None
        with connection.cursor(row_factory=dict_row) as cursor:
            action = cursor.execute(_LOCKED if lock else _PLAIN, (action_id,)).fetchone()
        if action is None:
            raise LookupError(f"no action {action_id}")
        return action

    @staticmethod
    def _by_key(connection: psycopg.Connection, key: str) -> dict | None:
        """The action that was proposed with this idempotency key, if any.

        この冪等性キーで提案された操作。なければ None。
        """
        with connection.cursor(row_factory=dict_row) as cursor:
            return cursor.execute("SELECT * FROM actions WHERE idempotency_key = %s", (key,)).fetchone()

    def _same_request(
        self,
        connection: psycopg.Connection,
        user_id: str,
        earlier: dict,
        action_type: str,
        target: str,
        reverses: uuid.UUID | None,
        permission: str,
    ) -> dict:
        """Return the earlier action if this is the same request sent again; refuse a key used for another.

        同じ依頼がもう一度送られたのなら、以前の操作を返す。別の依頼に使われたキーなら、断る。
        """
        same = (earlier["action_type"], earlier["target"], earlier["requested_by"], earlier["reverses"]) == (
            action_type, target, user_id, reverses,
        )  # fmt: skip
        if not same:
            why = "This idempotency key was used for a different request."
            self.access.deny(connection, user_id, permission, f"{action_type}:{target}", why)
        return earlier

    def _clean_reason(
        self, connection: psycopg.Connection, user_id: str, permission: str, resource: str, reason: str
    ) -> str:
        """The reason without surrounding spaces; refuse an empty one and one that holds a clear value.

        前後の空白を除いた理由。空の理由と、平文の値を含む理由は、断る。
        """
        reason = reason.strip()
        if not reason:
            self.access.deny(connection, user_id, permission, resource, "A reason is required.")
        if remaining_shapes(reason):
            why = "Write the reason without personal or card data."
            self.access.deny(connection, user_id, permission, resource, why)
        return reason

    def _ready_to_submit(
        self, connection: psycopg.Connection, user_id: str, permission: str, resource: str, dispute_id: str
    ) -> None:
        """Refuse a representment whose required evidence is incomplete or that has no draft.

        必要な証拠がそろっていない反論と、下書きのない反論は、断る。
        """
        pack = assemble(connection, dispute_id)
        if not pack.sufficient:
            why = "Required evidence is missing: " + (
                ", ".join(pack.missing) or "the dispute's category is unknown"
            )
            self.access.deny(connection, user_id, permission, resource, why + ".")
        drafted = connection.execute(
            "SELECT 1 FROM drafts WHERE dispute_id = %s AND status IN ('drafted', 'degraded') LIMIT 1",
            (dispute_id,),
        ).fetchone()
        if drafted is None:
            why = "No representment has been drafted for this dispute yet."
            self.access.deny(connection, user_id, permission, resource, why)

    def _store(
        self,
        connection: psycopg.Connection,
        user_id: str,
        permission: str,
        resource: str,
        values: tuple,
        dry_run: bool = False,
    ) -> dict | None:
        """Insert a proposal. The database sets the approvals it needs and may refuse it.

        Out: the action, or None when another request with the same idempotency key got there
        first (the caller then answers with that request's action).

        An action that needs no approver (a small refund) is approved at once, by the same rule;
        the database checks that too.

        提案を挿入する。必要な承認は、データベースが入れる。データベースが断ることもある。
        出力: 操作。同じ冪等性キーの別の依頼が先に入っていたときは None（呼ぶ側が、その依頼の操作で答える）。
        承認者の要らない操作（少額の返金）は、同じ決まりによって、その場で承認済みになる。
        それも、データベースが確かめる。
        """
        action_id = values[0]
        try:
            if dry_run:
                with connection.transaction(force_rollback=True):
                    connection.execute(_INSERT, values)
                    draft = self._load(connection, action_id)
                return draft | {"action_id": None, "status": "not_created", "idempotency_key": None}
            connection.execute(_INSERT, values)
        except psycopg.errors.RaiseException as refused:
            self.access.deny(connection, user_id, permission, resource, refused.diag.message_primary)
        except psycopg.errors.UniqueViolation as clash:
            if clash.diag.constraint_name == "actions_idempotency_key":
                connection.rollback()
                return None
            why = "An action of this type is already open on this target."
            self.access.deny(connection, user_id, permission, resource, why)
        action = self._load(connection, action_id)
        if action["required_approvals"] == 0:
            connection.execute(
                "UPDATE actions SET status = 'approved', acted_by = %s "
                "WHERE action_id = %s AND status = 'proposed'",
                (user_id, action_id),
            )
            action = self._load(connection, action_id)
        return action
