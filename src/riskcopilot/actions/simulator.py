"""The simulator: stands in for the payment systems that would hold a payout, issue a refund,
block a card or take a representment.

    workflow --apply(action ID, ...)--> simulator.operations   one row per action
    workflow <--read(action ID)-------- the row as the simulator holds it

The simulator knows nothing of approvals. It does what it is asked, once: the action's ID is the
key, so the same request sent twice has one effect and the second answer equals the first.
That is what makes a retry after a failure safe.

For drills and tests it can be told to misbehave:

    unavailable    it does not answer; nothing is applied
    wrong_amount   it applies half the amount it was asked for; verification must notice

It is a stand-in. Nothing here reaches a real payment system, and a block or a hold made here does
not change how later transactions are scored.

シミュレーター: 支払いの保留、返金、カードのブロック、反論の受け付けを行う外の決済システムの代わり。

シミュレーターは、承認のことを何も知らない。頼まれたことを、1回だけ行う: 操作の ID がキーなので、
同じ依頼を2回送っても効果は1つで、2回目の答えは1回目と同じになる。障害のあとのやり直しが安全なのは、このため。

訓練とテストのために、わざと誤動作させられる:

    unavailable    答えない。何も実行されない
    wrong_amount   頼まれた金額の半分で実行する。確認が、それに気づかなければならない

これは代用品。本物の決済システムには何も届かない。ここで行ったブロックや保留は、そのあとの取引の採点を変えない。
"""

import uuid
from dataclasses import dataclass
from datetime import datetime, timedelta
from decimal import Decimal

import psycopg

UNAVAILABLE = "unavailable"
WRONG_AMOUNT = "wrong_amount"
FAULTS = (UNAVAILABLE, WRONG_AMOUNT)
ACTIVE, UNDONE = "active", "undone"
_COLUMNS = "action_id, operation, target, amount, days, state, reference, undoes"


class SimulatorUnavailable(Exception):
    """The simulator did not answer. Nothing was applied; the request can be sent again.

    シミュレーターが答えなかった。何も実行されていない。依頼は、もう一度送れる。
    """


@dataclass(frozen=True)
class Operation:
    """One operation as the simulator holds it. `undoes` names the operation a reversal took back.

    シミュレーターが持っている操作1件。`undoes` は、取り消しが元に戻した操作を指す。
    """

    action_id: uuid.UUID
    operation: str
    target: str
    amount: Decimal | None
    days: int | None
    state: str
    reference: str
    undoes: uuid.UUID | None


class Simulator:
    """The payment systems outside, reduced to one table.

    外の決済システムを、1つの表にまとめたもの。
    """

    def __init__(self, fault: str | None = None) -> None:
        """Behave normally, or with one of the `FAULTS`. / 正常に動く。または、`FAULTS` のどれかで動く。"""
        if fault is not None and fault not in FAULTS:
            raise ValueError(f"unknown fault {fault!r}")
        self.fault = fault

    def read(self, connection: psycopg.Connection, action_id: uuid.UUID) -> Operation | None:
        """The operation recorded for an action, or None if there is none.

        ある操作について記録されているもの。なければ None。
        """
        row = connection.execute(
            f"SELECT {_COLUMNS} FROM simulator.operations WHERE action_id = %s",  # noqa: S608
            (action_id,),
        ).fetchone()
        return None if row is None else Operation(*row)

    def active(self, connection: psycopg.Connection, operation: str, target: str) -> Operation | None:
        """The operation of this kind that is in effect on a target now, or None.

        Example: ("payout_hold", "M-20431") -> the hold on that merchant, if it is held.

        この対象に、いま効いているこの種類の操作。なければ None。
        """
        row = connection.execute(
            f"SELECT {_COLUMNS} FROM simulator.operations "  # noqa: S608
            "WHERE operation = %s AND target = %s AND state = %s ORDER BY applied_at DESC LIMIT 1",
            (operation, target, ACTIVE),
        ).fetchone()
        return None if row is None else Operation(*row)

    def apply(
        self,
        connection: psycopg.Connection,
        action_id: uuid.UUID,
        operation: str,
        target: str,
        amount: Decimal | None,
        days: int | None,
    ) -> Operation:
        """Carry out an operation once. A second call with the same action ID changes nothing.

        In: a connection, the action's ID, what to do, on what, how much, for how long.
        Out: the operation as recorded. Raises `SimulatorUnavailable` when told to be unavailable.

        操作を1回だけ実行する。同じ操作の ID での2回目の呼び出しは、何も変えない。
        """
        self._answer_or_raise()
        if self.fault == WRONG_AMOUNT and amount is not None:
            amount = (amount / 2).quantize(Decimal("0.01"))
        self._record(connection, action_id, operation, target, amount, days, None)
        return self.read(connection, action_id)

    def undo(self, connection: psycopg.Connection, action_id: uuid.UUID, original_id: uuid.UUID) -> Operation:
        """Take back an earlier operation: release the hold, recover the refund, lift the block.

        In: a connection, the ID of the reversing action, the ID of the action to take back.
        Out: the reversal as recorded. Like `apply`, it has one effect however often it is called.

        以前の操作を元に戻す: 保留を解除する、返金を取り戻す、ブロックを外す。
        `apply` と同じく、何回呼んでも効果は1つ。
        """
        self._answer_or_raise()
        original = self.read(connection, original_id)
        if original is None:
            raise LookupError(f"the simulator holds no operation {original_id}")
        self._record(
            connection, action_id, f"undo_{original.operation}", original.target, original.amount,
            original.days, original_id,
        )  # fmt: skip
        connection.execute(
            "UPDATE simulator.operations SET state = %s, undone_at = now() "
            "WHERE action_id = %s AND state = %s",
            (UNDONE, original_id, ACTIVE),
        )
        return self.read(connection, action_id)

    def pending_settlement(self, connection: psycopg.Connection, merchant_id: str, now: datetime) -> Decimal:
        """What the merchant is owed and has not been paid yet: payments minus refunds since the
        start of the day before `now` (UTC). The assumption is a settlement one day after the sale.

        Example: payments of 417,603.02 and refunds of 100,075.04 since yesterday -> 317,527.98.

        加盟店に、まだ支払われていない金額: `now` の前日の 0 時（UTC）からの、支払いから返金を引いたもの。
        売上の翌日に精算する、という仮定を置いている。
        """
        since = (now - timedelta(days=1)).replace(hour=0, minute=0, second=0, microsecond=0)
        owed = connection.execute(
            "SELECT coalesce(sum(CASE txn_kind WHEN 'purchase' THEN amount ELSE -amount END), 0) "
            "FROM transactions WHERE merchant_id = %s AND txn_type = 'payment' "
            "AND occurred_at >= %s AND occurred_at <= %s",
            (merchant_id, since, now),
        ).fetchone()[0]
        return max(owed, Decimal("0.00"))

    def _answer_or_raise(self) -> None:
        """Raise when the simulator was told not to answer.

        答えないよう指示されているときは、例外を出す。
        """
        if self.fault == UNAVAILABLE:
            raise SimulatorUnavailable("The payment system did not answer. Nothing was changed.")

    @staticmethod
    def _record(
        connection: psycopg.Connection,
        action_id: uuid.UUID,
        operation: str,
        target: str,
        amount: Decimal | None,
        days: int | None,
        undoes: uuid.UUID | None,
    ) -> None:
        """Write the operation unless one with this action ID exists already.

        この操作の ID の行がまだなければ、操作を書く。
        """
        connection.execute(
            "INSERT INTO simulator.operations "
            "(action_id, operation, target, amount, days, reference, undoes) "
            "VALUES (%s, %s, %s, %s, %s, %s, %s) ON CONFLICT (action_id) DO NOTHING",
            (action_id, operation, target, amount, days, f"SIM-{uuid.uuid4().hex[:12].upper()}", undoes),
        )
