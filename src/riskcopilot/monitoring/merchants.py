"""Merchant risk monitoring: did a merchant's refund rate jump, and what kind of problem is it?

This answers the brief's sample question 3 ("Why did merchant M-20431's refund rate triple this
week, and is it fraud, an operational issue or abuse?") by counting, in the order policy POL-015
prescribes. No language model decides the cause; a model may only put the result into words.

    1. the rate   refunds / card payments in the last 7 days, against the same before that;
                  it is "above the review threshold" when it at least doubled with 20 or more refunds
    2. the cause  fraud             a large share of the refunds went to customers of a fraud ring
                  refund abuse      a large share went to customers with 4 or more refunds here in 30 days
                  operational issue the refunds are spread over many customers, one each
                  unclear           the rate jumped and none of the three patterns fits

The numbers of step 1 and the "4 refunds in 30 days" are those of the policies; a test keeps them
equal. The shares that separate the causes (30% and 80%) are our own assumptions.

加盟店リスクの監視: 加盟店の返金率は跳ね上がったか。それは、どういう種類の問題か。

課題文のサンプル質問 3（「加盟店 M-20431 の返金率が今週3倍になったのはなぜか。
不正か、運用の問題か、悪用か」）に、ポリシー POL-015 が定める順番で数えて答える。
原因を決めるのは、言語モデルではない。モデルがしてよいのは、
結果を文章にすることだけ。

    1. 率     直近 7 日の「返金 ÷ カード支払い」を、それ以前と比べる。
              2 倍以上になり、返金が 20 件以上あれば、「見直しのしきい値を超えた」とする
    2. 原因   不正         返金の多くが、不正グループの顧客に渡っている
              返金の悪用   返金の多くが、この加盟店で 30 日に 4 回以上返金を受けた顧客に渡っている
              運用の問題   返金が、多くの顧客に 1 件ずつ散らばっている
              不明         率は跳ね上がったが、3つのどの型にも当てはまらない

手順 1 の数字と「30 日に 4 回」は、ポリシーの数字。テストが、等しいことを保つ。
原因を分ける割合（30% と 80%）は、自分たちの仮定。
"""

from dataclasses import asdict, dataclass
from datetime import datetime, timedelta

import psycopg

REFUND_RATE_WINDOW_DAYS = 7
REFUND_RATE_RATIO = 2.0
REFUND_RATE_MIN_REFUNDS = 20
REFUND_ABUSE_REFUNDS = 4
REFUND_ABUSE_DAYS = 30
# Our assumptions: the share of refunds that makes a pattern the cause, and how spread out
# refunds are when each customer got about one.
# 自分たちの仮定: ある型を原因とみなす返金の割合と、顧客1人に約1件のときの散らばり方。
CAUSE_SHARE = 0.3
SPREAD_SHARE = 0.8

FRAUD, REFUND_ABUSE, OPERATIONAL, UNCLEAR, NO_FINDING = (
    "fraud", "refund_abuse", "operational_issue", "unclear", "no_finding",
)  # fmt: skip
_DELIVERY_WORDS = ("deliver", "not received", "never received", "did not arrive", "never arrived")


@dataclass(frozen=True)
class RefundAnalysis:
    """The refund rate of one merchant, what the refunds look like, and the cause that follows.

    `explanation` lists the facts in sentences, each with its numbers, in the order they were checked.

    加盟店1つの返金率、返金のようす、そこから導かれる原因。
    `explanation` は、確かめた順に、事実を数字つきの文で並べる。
    """

    merchant_id: str
    window_days: int
    recent_purchases: int
    recent_refunds: int
    recent_rate: float
    earlier_purchases: int
    earlier_refunds: int
    earlier_rate: float
    ratio: float | None
    above_review_threshold: bool
    refunded_customers: int
    refunds_in_abuse_period: int
    repeat_customers: int
    refunds_to_repeat_customers: int
    refunds_to_ring_customers: int
    delivery_complaints: int
    cause: str
    explanation: tuple[str, ...]

    def as_dict(self) -> dict:
        """The analysis as a JSON-ready dictionary. / 分析を、そのまま JSON にできる辞書にする。"""
        return asdict(self) | {"explanation": list(self.explanation)}


def refund_analysis(connection: psycopg.Connection, merchant_id: str, now: datetime) -> RefundAnalysis:
    """Analyse the refunds of one merchant as of `now`.

    In: a connection, the merchant, the moment to treat as now. Out: a `RefundAnalysis`.
    Example: M-20431 with 54 refunds on 254 payments this week against 73 on 967 before
    -> rate 0.213 against 0.075, ratio 2.82, above the threshold; 52 customers for 54 refunds,
    none in a ring -> "operational_issue".

    `now` の時点での、加盟店1つの返金を分析する。
    """
    recent_from = now - timedelta(days=REFUND_RATE_WINDOW_DAYS)
    abuse_from = now - timedelta(days=REFUND_ABUSE_DAYS)
    counts = connection.execute(
        "SELECT count(*) FILTER (WHERE txn_kind = 'purchase' AND occurred_at > %(recent)s), "
        "       count(*) FILTER (WHERE txn_kind = 'refund' AND occurred_at > %(recent)s), "
        "       count(*) FILTER (WHERE txn_kind = 'purchase' AND occurred_at <= %(recent)s), "
        "       count(*) FILTER (WHERE txn_kind = 'refund' AND occurred_at <= %(recent)s), "
        "       count(DISTINCT customer_ref) FILTER (WHERE txn_kind = 'refund' AND occurred_at > %(recent)s) "
        "FROM transactions "
        "WHERE merchant_id = %(merchant)s AND txn_type = 'payment' AND occurred_at <= %(now)s",
        {"merchant": merchant_id, "recent": recent_from, "now": now},
    ).fetchone()
    recent_purchases, recent_refunds, earlier_purchases, earlier_refunds, refunded_customers = counts
    recent_rate = recent_refunds / max(recent_purchases, 1)
    earlier_rate = earlier_refunds / max(earlier_purchases, 1)
    ratio = round(recent_rate / earlier_rate, 2) if earlier_rate else None
    above = (
        recent_refunds >= REFUND_RATE_MIN_REFUNDS
        and recent_rate > 0
        and (ratio is None or ratio >= REFUND_RATE_RATIO)
    )
    in_period, repeat_customers, to_repeat, to_rings = connection.execute(
        "WITH refunds AS ("
        "    SELECT customer_ref, count(*) AS n FROM transactions "
        "    WHERE merchant_id = %(merchant)s AND txn_kind = 'refund' "
        "      AND occurred_at > %(since)s AND occurred_at <= %(now)s GROUP BY customer_ref) "
        "SELECT coalesce(sum(n), 0), count(*) FILTER (WHERE n >= %(often)s), "
        "       coalesce(sum(n) FILTER (WHERE n >= %(often)s), 0), "
        "       coalesce(sum(n) FILTER (WHERE customer_ref IN (SELECT customer_ref FROM ring_members)), 0) "
        "FROM refunds",
        {"merchant": merchant_id, "since": abuse_from, "now": now, "often": REFUND_ABUSE_REFUNDS},
    ).fetchone()
    complaints = connection.execute(
        "SELECT count(*) FROM documents d WHERE d.kind = 'complaint' AND d.received_at > %(recent)s "
        "AND d.received_at <= %(now)s AND lower(d.body) LIKE ANY (%(words)s) AND EXISTS ("
        "    SELECT 1 FROM transactions t WHERE t.merchant_id = %(merchant)s AND t.txn_kind = 'refund' "
        "      AND t.occurred_at > %(recent)s AND t.email_token = d.sender_email_token)",
        {
            "merchant": merchant_id,
            "recent": recent_from - timedelta(days=3),
            "now": now,
            "words": [f"%{word}%" for word in _DELIVERY_WORDS],
        },
    ).fetchone()[0]

    facts = [
        f"In the last {REFUND_RATE_WINDOW_DAYS} days: {recent_refunds} refunds on {recent_purchases} card "
        f"payments (rate {recent_rate:.3f}). Before that: {earlier_refunds} on {earlier_purchases} "
        f"(rate {earlier_rate:.3f})."
    ]
    if above:
        times = "from zero" if ratio is None else f"{ratio} times the earlier rate"
        facts.append(
            f"The rate is {times}, with at least {REFUND_RATE_MIN_REFUNDS} refunds: above the review "
            "threshold of POL-015."
        )
    else:
        facts.append("The refund rate is below the review threshold of POL-015.")
    in_period = int(in_period)
    if in_period and to_rings / in_period >= CAUSE_SHARE:
        cause = FRAUD
        facts.append(
            f"{to_rings} of the {in_period} refunds of the last {REFUND_ABUSE_DAYS} days went to customers "
            "who belong to a suspected fraud ring (POL-012)."
        )
    elif in_period and to_repeat / in_period >= CAUSE_SHARE:
        cause = REFUND_ABUSE
        facts.append(
            f"{to_repeat} of the {in_period} refunds of the last {REFUND_ABUSE_DAYS} days went to "
            f"{repeat_customers} customers with {REFUND_ABUSE_REFUNDS} or more refunds each (POL-016)."
        )
    elif above and refunded_customers / recent_refunds >= SPREAD_SHARE:
        cause = OPERATIONAL
        facts.append(
            f"The {recent_refunds} refunds went to {refunded_customers} different customers. Of the "
            f"{in_period} refunds of the last {REFUND_ABUSE_DAYS} days, {to_rings} went to customers of a "
            f"fraud ring and {to_repeat} to customers with repeated refunds: the pattern of an operational "
            "problem (POL-015)."
        )
        if complaints:
            facts.append(f"{complaints} of these customers complained about a delivery in the same days.")
    elif above:
        cause = UNCLEAR
        facts.append("None of the three patterns of POL-015 fits. A person has to look at the refunds.")
    else:
        cause = NO_FINDING
    return RefundAnalysis(
        merchant_id, REFUND_RATE_WINDOW_DAYS, recent_purchases, recent_refunds, round(recent_rate, 4),
        earlier_purchases, earlier_refunds, round(earlier_rate, 4), ratio, above, refunded_customers,
        in_period, repeat_customers, int(to_repeat), int(to_rings), complaints, cause, tuple(facts),
    )  # fmt: skip


def profile(connection: psycopg.Connection, merchant_id: str, now: datetime) -> dict | None:
    """What is known about one merchant: who it is, how busy it is, disputes, rings, refunds.

    In: a connection, the merchant ID, the moment to treat as now. Out: a JSON-ready dictionary
    without any clear value (the settlement account is a token), or None for an unknown merchant.

    加盟店1つについて分かっていること: どこの誰か、取引の量、異議、不正グループ、返金。
    出力: そのまま JSON にできる辞書（平文の値は入らない。精算口座はトークン）。知らない加盟店には None。
    """
    row = connection.execute(
        "SELECT merchant_id, legal_name, category, city, onboarded_on, settlement_account_token "
        "FROM merchants WHERE merchant_id = %s",
        (merchant_id,),
    ).fetchone()
    if row is None:
        return None
    names = ("merchant_id", "legal_name", "category", "city", "onboarded_on", "settlement_account_token")
    week = now - timedelta(days=REFUND_RATE_WINDOW_DAYS)
    payments, customers, volume = connection.execute(
        "SELECT count(*), count(DISTINCT customer_ref), coalesce(sum(amount), 0) FROM transactions "
        "WHERE merchant_id = %s AND txn_type = 'payment' AND txn_kind = 'purchase' "
        "AND occurred_at > %s AND occurred_at <= %s",
        (merchant_id, week, now),
    ).fetchone()
    open_disputes, disputed = connection.execute(
        "SELECT count(*), coalesce(sum(amount), 0) FROM disputes WHERE merchant_id = %s AND status = 'open'",
        (merchant_id,),
    ).fetchone()
    rings = [
        ring_id
        for (ring_id,) in connection.execute(
            "SELECT DISTINCT r.ring_id FROM rings r JOIN ring_transactions rt USING (ring_id) "
            "JOIN transactions t USING (txn_id) "
            "WHERE t.merchant_id = %s AND r.status IN ('suspected', 'confirmed') ORDER BY 1",
            (merchant_id,),
        )
    ]
    return dict(zip(names, row, strict=True)) | {
        "payments_last_7_days": payments,
        "customers_last_7_days": customers,
        "payment_volume_last_7_days": str(volume),
        "open_disputes": open_disputes,
        "open_disputed_amount": str(disputed),
        "rings": rings,
        "refunds": refund_analysis(connection, merchant_id, now).as_dict(),
    }
