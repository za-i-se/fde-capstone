"""What a proposal says besides the request itself: the evidence, the expected impact, the rollback plan.

The brief asks that a privileged action is proposed "with the evidence, expected customer or
merchant impact and rollback plan". All three are built here, by code, from stored records:

    evidence   references to records that exist (a case, a ring, a dispute, a document, a policy);
               what the proposer names is checked, and what the system knows is added
    impact     numbers read from the data (what is held, how many payments and customers a day,
               what was refunded before), and fixed sentences for what cannot be counted
    rollback   one fixed sentence per action type (rules.py)

No language model writes any of it. An approver decides on facts that can be opened.

提案が、依頼そのもののほかに述べること: 証拠、影響の見込み、取り消し方。

課題文は、特権操作を「証拠、顧客や加盟店への影響の見込み、rollback の計画つきで」提案することを求めている。
3つとも、ここで、コードが、保存されている記録から組み立てる:

    証拠      実在する記録への参照（ケース、不正グループ、異議、文書、ポリシー）。
              提案者が挙げたものは実在を確かめ、システムが知っているものを足す
    影響      データから読んだ数字（止まる金額、1日あたりの支払いと顧客の数、これまでの返金）と、
              数えられないことについての決まった文
    取り消し方  操作の種類ごとの決まった文（rules.py）

どれも、言語モデルは書かない。承認者は、開いて確かめられる事実をもとに判断する。
"""

from collections.abc import Iterable
from datetime import datetime, timedelta
from decimal import Decimal

import psycopg

from riskcopilot.actions.rules import (
    BLOCK_ACCOUNT,
    BLOCK_CARD,
    BLOCK_MERCHANT,
    PAYOUT_HOLD,
    POLICY_OF,
    REFUND,
    REPRESENTMENT,
)
from riskcopilot.actions.simulator import Simulator

# How a reference of each kind is looked up. Example: "case:18321", "ring:RING-0007", "txn:T-1".
# 参照の種類ごとの、探し方。
_LOOKUPS = {
    "case": "SELECT 1 FROM cases WHERE case_id::text = %s",
    "ring": "SELECT 1 FROM rings WHERE ring_id = %s",
    "dispute": "SELECT 1 FROM disputes WHERE dispute_id = %s",
    "txn": "SELECT 1 FROM transactions WHERE txn_id = %s",
    "alert": "SELECT 1 FROM alerts WHERE alert_id::text = %s",
    "draft": "SELECT 1 FROM drafts WHERE draft_id::text = %s",
}
# References that are the ID of a document or a note as it is. Example: "policy:POL-004".
# そのまま文書やメモの ID になっている参照。
_DOCUMENT_KINDS = ("policy", "evidence", "complaint")
_TARGET_LOOKUPS = {
    PAYOUT_HOLD: "SELECT 1 FROM merchants WHERE merchant_id = %s",
    BLOCK_MERCHANT: "SELECT 1 FROM merchants WHERE merchant_id = %s",
    REFUND: "SELECT 1 FROM transactions WHERE txn_id = %s",
    BLOCK_CARD: "SELECT 1 FROM transactions WHERE card_token = %s LIMIT 1",
    BLOCK_ACCOUNT: "SELECT 1 FROM transactions WHERE customer_ref = %s LIMIT 1",
    REPRESENTMENT: "SELECT 1 FROM disputes WHERE dispute_id = %s",
}
RECENT_DAYS = 7
BLOCK_LOOKBACK_DAYS = 30


def check_target(connection: psycopg.Connection, action_type: str, target: str) -> None:
    """Raise `LookupError` unless the thing the action is aimed at exists.

    操作の対象が実在しなければ、`LookupError` を出す。
    """
    if connection.execute(_TARGET_LOOKUPS[action_type], (target,)).fetchone() is None:
        raise LookupError(f"no such target for {action_type}: {target}")


def reference_exists(connection: psycopg.Connection, reference: str) -> bool:
    """Whether a reference names a stored record. Example: "dispute:CB-77812" -> True.

    参照が、保存されている記録を指しているかどうか。
    """
    kind, _, key = reference.partition(":")
    if kind in _DOCUMENT_KINDS:
        return (
            connection.execute("SELECT 1 FROM documents WHERE doc_id = %s", (reference,)).fetchone()
            is not None
        )
    if kind == "note":
        return (
            connection.execute("SELECT 1 FROM case_notes WHERE note_id = %s", (reference,)).fetchone()
            is not None
        )
    if kind not in _LOOKUPS or not key:
        return False
    return connection.execute(_LOOKUPS[kind], (key,)).fetchone() is not None


def case_of(connection: psycopg.Connection, action_type: str, target: str) -> int | None:
    """The open case an action belongs to when the proposer names none: that of the one customer concerned.

    A refund concerns the customer of the purchase, an account block the customer themselves.
    The other types concern a merchant, a card or a dispute, and have no case of their own.

    提案者がケースを挙げなかったときに、操作が属する開いているケース: 関係する顧客1人のケース。
    返金は、購入した顧客に関係する。アカウントのブロックは、その顧客本人に関係する。
    ほかの種類は、加盟店・カード・異議に関係し、自分のケースを持たない。
    """
    if action_type == REFUND:
        query = (
            "SELECT c.case_id FROM cases c JOIN transactions t USING (customer_ref) "
            "WHERE t.txn_id = %s AND c.status = 'open'"
        )
    elif action_type == BLOCK_ACCOUNT:
        query = "SELECT case_id FROM cases WHERE customer_ref = %s AND status = 'open'"
    else:
        return None
    row = connection.execute(query, (target,)).fetchone()
    return None if row is None else row[0]


def evidence_for(
    connection: psycopg.Connection, action_type: str, target: str, named: Iterable[str], case_id: int | None
) -> list[str]:
    """The references of a proposal: what the proposer named, checked, plus what the system knows.

    In: a connection, the action type and target, the references the proposer named, the case.
    Out: the references without repeats, the proposer's first. Raises `ValueError` for a
    reference that names nothing stored, so that no proposal rests on a record that does not exist.

    Example: ("payout_hold", "M-20431", ["case:18321"], None)
             -> ["case:18321", "policy:POL-004", "ring:..."]

    提案の参照: 提案者が挙げたもの（実在を確かめる）と、システムが知っているもの。
    保存されていないものを指す参照には、`ValueError` を出す。実在しない記録に頼る提案を作らないため。
    """
    references = [reference.strip() for reference in named if reference.strip()]
    for reference in references:
        if not reference_exists(connection, reference):
            raise ValueError(f"The evidence {reference} was not found.")
    if case_id is not None:
        references.append(f"case:{case_id}")
    references.append(f"policy:{POLICY_OF[action_type]}")
    references.extend(_known_evidence(connection, action_type, target))
    return list(dict.fromkeys(references))


def _known_evidence(connection: psycopg.Connection, action_type: str, target: str) -> list[str]:
    """References the system can add on its own for this target.

    この対象について、システムが自分で足せる参照。
    """
    if action_type in (PAYOUT_HOLD, BLOCK_MERCHANT):
        # The rings the merchant's transactions belong to, and its largest open disputes.
        # その加盟店の取引が属する不正グループと、金額の大きい開いている異議。
        query = (
            "(SELECT DISTINCT 'ring:' || r.ring_id FROM rings r JOIN ring_transactions rt USING (ring_id) "
            " JOIN transactions t USING (txn_id) "
            " WHERE t.merchant_id = %s AND r.status IN ('suspected', 'confirmed') ORDER BY 1 LIMIT 5) "
            "UNION ALL (SELECT 'dispute:' || dispute_id FROM disputes "
            " WHERE merchant_id = %s AND status = 'open' ORDER BY amount DESC, dispute_id LIMIT 5)"
        )
        return [row[0] for row in connection.execute(query, (target, target))]
    elif action_type == REFUND:
        query = (
            "SELECT 'txn:' || %s UNION ALL "
            "(SELECT 'dispute:' || dispute_id FROM disputes WHERE txn_id = %s ORDER BY dispute_id)"
        )
        return [row[0] for row in connection.execute(query, (target, target))]
    elif action_type == BLOCK_CARD:
        query = (
            "SELECT DISTINCT 'case:' || c.case_id FROM cases c JOIN transactions t USING (customer_ref) "
            "WHERE t.card_token = %s AND c.status = 'open' ORDER BY 1 LIMIT 5"
        )
    elif action_type == BLOCK_ACCOUNT:
        query = "SELECT 'case:' || case_id FROM cases WHERE customer_ref = %s AND status = 'open'"
    else:
        query = (
            "SELECT 'dispute:' || %s UNION ALL "
            "(SELECT doc_id FROM documents WHERE kind = 'evidence' AND dispute_id = %s "
            " AND extraction <> 'unreadable' ORDER BY doc_id) UNION ALL "
            "(SELECT 'draft:' || draft_id FROM drafts WHERE dispute_id = %s "
            " AND status IN ('drafted', 'degraded') ORDER BY draft_id DESC LIMIT 1)"
        )
        return [row[0] for row in connection.execute(query, (target, target, target))]
    return [row[0] for row in connection.execute(query, (target,))]


def impact_of(
    connection: psycopg.Connection,
    simulator: Simulator,
    action_type: str,
    target: str,
    amount: Decimal | None,
    days: int | None,
    now: datetime,
) -> dict:
    """The expected impact of an action, as numbers read from the data and fixed sentences.

    In: a connection, the simulator (it knows what a merchant is owed), the action, and the moment
    to treat as now. Out: a dictionary that can be stored as JSON; amounts are strings.

    Example for a payout hold: {"held_amount": "317527.98", "days": 7, "payments_per_day": 41.6, ...}

    操作の影響の見込み。データから読んだ数字と、決まった文で表す。
    出力: JSON として保存できる辞書。金額は文字列。
    """
    if action_type in (PAYOUT_HOLD, BLOCK_MERCHANT):
        impact = _merchant_activity(connection, target, now)
        if action_type == PAYOUT_HOLD:
            impact |= {
                "held_amount": str(amount),
                "days": days,
                "release_due": (now + timedelta(days=days)).isoformat(),
                "pending_settlement": str(simulator.pending_settlement(connection, target, now)),
                "effect_on_merchant": f"The settlement of the held amount is delayed by up to {days} days.",
                "effect_on_customers": "Customers can still pay this merchant. Refunds already issued stay.",
            }
        else:
            impact |= {
                "effect_on_merchant": "Every payment to the merchant is refused while the block is in place.",
                "effect_on_customers": "Customers cannot pay this merchant until the block is removed.",
            }
        return impact
    if action_type == REFUND:
        return _refund_impact(connection, target, amount)
    if action_type in (BLOCK_CARD, BLOCK_ACCOUNT):
        return _instrument_activity(connection, action_type, target, now)
    return _representment_impact(connection, target, now)


def _merchant_activity(connection: psycopg.Connection, merchant_id: str, now: datetime) -> dict:
    """How busy a merchant was in the last days, and what is disputed there.

    その加盟店の、直近の数日の取引の量と、異議の状況。
    """
    payments, customers, volume = connection.execute(
        "SELECT count(*), count(DISTINCT customer_ref), coalesce(sum(amount), 0) FROM transactions "
        "WHERE merchant_id = %s AND txn_type = 'payment' AND txn_kind = 'purchase' "
        "AND occurred_at > %s AND occurred_at <= %s",
        (merchant_id, now - timedelta(days=RECENT_DAYS), now),
    ).fetchone()
    disputes, disputed = connection.execute(
        "SELECT count(*), coalesce(sum(amount), 0) FROM disputes WHERE merchant_id = %s AND status = 'open'",
        (merchant_id,),
    ).fetchone()
    return {
        "merchant_id": merchant_id,
        "window_days": RECENT_DAYS,
        "payments_per_day": round(payments / RECENT_DAYS, 1),
        "customers_in_window": customers,
        "payment_volume_per_day": str((volume / RECENT_DAYS).quantize(Decimal("0.01"))),
        "open_disputes": disputes,
        "open_disputed_amount": str(disputed),
    }


def _refund_impact(connection: psycopg.Connection, txn_id: str, amount: Decimal | None) -> dict:
    """What a refund changes: the purchase, what was refunded before, and the total afterwards.

    返金で変わること: 元の購入、これまでの返金、返金後の合計。
    """
    purchase, customer, merchant = connection.execute(
        "SELECT amount, customer_ref, merchant_id FROM transactions WHERE txn_id = %s", (txn_id,)
    ).fetchone()
    refunded = connection.execute(
        "SELECT (SELECT coalesce(sum(amount), 0) FROM transactions "
        "        WHERE txn_kind = 'refund' AND refund_of = %s) "
        "     + (SELECT coalesce(sum(amount), 0) FROM actions WHERE action_type = 'refund' AND target = %s "
        "        AND reverses IS NULL AND status IN ('proposed', 'approved', 'executed', 'verified'))",
        (txn_id, txn_id),
    ).fetchone()[0]
    return {
        "txn_id": txn_id,
        "customer_ref": customer,
        "merchant_id": merchant,
        "purchase_amount": str(purchase),
        "refunded_or_requested_before": str(refunded),
        "refund_amount": str(amount),
        "refunded_after": str(refunded + (amount or 0)),
        "effect_on_customer": "The customer receives the refund amount.",
        "effect_on_merchant": "The refund amount is taken from the merchant's settlement balance.",
    }


def _instrument_activity(
    connection: psycopg.Connection, action_type: str, target: str, now: datetime
) -> dict:
    """How much a card or a customer account was used lately: what a block would stop.

    カードや顧客のアカウントが、最近どれだけ使われたか: ブロックで止まるもの。
    """
    column = "card_token" if action_type == BLOCK_CARD else "customer_ref"
    payments, customers, merchants, last_used = connection.execute(
        "SELECT count(*), count(DISTINCT customer_ref), count(DISTINCT merchant_id), max(occurred_at) "  # noqa: S608
        f"FROM transactions WHERE {column} = %s AND occurred_at > %s AND occurred_at <= %s",
        (target, now - timedelta(days=BLOCK_LOOKBACK_DAYS), now),
    ).fetchone()
    what = "this card" if action_type == BLOCK_CARD else "this account"
    return {
        "target": target,
        "window_days": BLOCK_LOOKBACK_DAYS,
        "payments_in_window": payments,
        "customers_in_window": customers,
        "merchants_in_window": merchants,
        "last_used": None if last_used is None else last_used.isoformat(),
        "effect_on_customer": f"Every payment with {what} is refused while the block is in place.",
        "effect_on_merchants": "Merchants lose the payments that the block refuses.",
    }


def _representment_impact(connection: psycopg.Connection, dispute_id: str, now: datetime) -> dict:
    """What is at stake in a representment: the disputed amount and the time left.

    反論で争うもの: 異議の金額と、残りの時間。
    """
    amount, network, due_at, merchant = connection.execute(
        "SELECT amount, network, due_at, merchant_id FROM disputes WHERE dispute_id = %s", (dispute_id,)
    ).fetchone()
    return {
        "dispute_id": dispute_id,
        "merchant_id": merchant,
        "network": network,
        "disputed_amount": str(amount),
        "due_at": due_at.isoformat(),
        "hours_left": round((due_at - now).total_seconds() / 3600, 1),
        "effect_on_merchant": "If the network accepts it, the merchant keeps the disputed amount.",
        "effect_on_customer": "If the network accepts it, the chargeback is not paid to the customer.",
    }


def _effects_last(item: tuple[str, object]) -> tuple[bool, str]:
    """Sort key that puts the numbers of an impact first and its sentences last.

    影響のうち、数字を先に、文を後に並べるための並べ替えのキー。
    """
    return item[0].startswith("effect_"), item[0]


def describe(action: dict) -> str:
    """A proposal as text: the request, the approvals it needs, evidence, impact, rollback plan.

    In: an action as `workflow` returns it. Out: lines of English text, for the command line and
    for the copilot's answer.

    提案を文章にする: 依頼、必要な承認、証拠、影響、取り消し方。
    """
    what = action["action_type"] if action["reverses"] is None else f"reversal of {action['action_type']}"
    amount = "" if action["amount"] is None else f", amount {action['amount']}"
    days = "" if action["days"] is None else f", {action['days']} days"
    needs = (
        "no approver"
        if action["required_approvals"] == 0
        else f"{action['required_approvals']} approver(s)"
        + (", one of them level 2" if action["requires_level2"] else "")
    )
    lines = [
        f"Action {action['action_id']}",
        f"  {what} on {action['target']}{amount}{days}",
        f"  status: {action['status']}   requested by: {action['requested_by']}",
        f"  needs: {needs}   approved by: {', '.join(action['approved_by']) or '-'}",
        f"  why these approvals: {action['approval_basis']}",
        f"  judged by: {action['policy_version']}",
        f"  reason: {action['reason']}",
        "  evidence: " + ", ".join(action["evidence"]),
        "  expected impact:",
        *(f"    {name}: {value}" for name, value in sorted(action["impact"].items(), key=_effects_last)),
        f"  rollback plan: {action['rollback_plan']}",
    ]
    if action.get("execution_ref"):
        lines.append(f"  executed as: {action['execution_ref']}")
    return "\n".join(lines)
