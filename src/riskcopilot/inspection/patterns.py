"""Rows that look like fraud, by rules a person can check on the file itself.

A stranger's file is not given to the fraud model: the model was trained on our own fields and
history, and a score for data it has never seen the like of would mean nothing. These rules need
only what any transaction file has (who paid, how much, when, from which device) and each one
says in a sentence why it fired.

不正らしい行を、ファイルそのものを見て人が確かめられる規則で挙げる。

知らない人のファイルは、不正検知のモデルには渡さない。モデルは私たちの項目と履歴で学習していて、
見たことのない種類のデータに付けた点数には、意味がない。ここの規則が使うのは、どの取引ファイルにも
あるもの（誰が、いくら、いつ、どの端末から払ったか）だけで、どれも、なぜ当てはまったかを1文で言える。
"""

from collections import defaultdict
from dataclasses import dataclass
from datetime import datetime, timedelta
from decimal import Decimal
from statistics import median

from riskcopilot.inspection.checks import Finding

SUSPECTED = {
    "RAPID": "The same card or customer paid five times or more within ten minutes",
    "DOUBLE": "The same amount to the same merchant again within two minutes",
    "DECLINES": "Five or more declined payments of one card or customer within thirty minutes (card testing)",
    "SHARED_DEVICE": "One device used by four or more customers",
    "SHARED_NETWORK": "One network address used by eight or more customers",
    "OUTLIER": "An amount among the largest of the file and twenty times the usual one or more",
}
RAPID_COUNT, RAPID_WINDOW = 5, timedelta(minutes=10)
DOUBLE_WINDOW = timedelta(minutes=2)
DECLINE_COUNT, DECLINE_WINDOW = 5, timedelta(minutes=30)
DEVICE_CUSTOMERS, NETWORK_CUSTOMERS = 4, 8
OUTLIER_ROWS, OUTLIER_TIMES, OUTLIER_SHARE = 20, 20, 200
_DECLINED = ("declin", "fail", "reject", "denied", "refus", "error", "insufficient", "blocked")


@dataclass(frozen=True)
class Payment:
    """One row that passed the checks, as far as it could be read as a transaction.

    `payer` is the card where there is one and the customer otherwise; a field the file does not
    have is None.

    確認を通った行1つ。取引として読めた範囲の内容。
    `payer` は、カードがあればカード、なければ顧客。ファイルにない項目は None。
    """

    row: int
    payer: str | None
    at: datetime | None
    amount: Decimal | None
    merchant: str | None = None
    device: str | None = None
    network: str | None = None
    customer: str | None = None
    declined: bool = False


def is_declined(status: str) -> bool:
    """Whether a status says that the payment did not go through. Example: "DECLINED" -> True; "ok" -> False.

    状態が、支払いが通らなかったことを表しているかどうか。
    """
    return any(word in status.lower() for word in _DECLINED)


def _bursts(payments: list[Payment], count: int, window: timedelta) -> set[int]:
    """Rows that belong to a run of `count` or more payments of one payer inside `window`.

    1人の支払い元による、`window` の中の `count` 件以上の連続に含まれる行。
    """
    rows: set[int] = set()
    by_payer: dict[str, list[Payment]] = defaultdict(list)
    for payment in payments:
        if payment.payer and payment.at:
            by_payer[payment.payer].append(payment)
    for group in by_payer.values():
        group.sort(key=lambda payment: payment.at)
        start = 0
        for end, payment in enumerate(group):
            while payment.at - group[start].at > window:
                start += 1
            if end - start + 1 >= count:
                rows.update(inside.row for inside in group[start : end + 1])
    return rows


def _shared(payments: list[Payment], place: str, customers: int) -> set[int]:
    """Rows on a device or a network address that `customers` or more different payers used.

    `customers` 人以上の違う支払い元が使った、端末またはネットワークのアドレスの上の行。
    """
    users: dict[str, set[str]] = defaultdict(set)
    for payment in payments:
        who = payment.customer or payment.payer
        if getattr(payment, place) and who:
            users[getattr(payment, place)].add(who)
    crowded = {where for where, who in users.items() if len(who) >= customers}
    return {payment.row for payment in payments if getattr(payment, place) in crowded}


def suspected(payments: list[Payment]) -> list[Finding]:
    """The rows that look like fraud, one finding per row and rule. A rule without its fields finds nothing.

    不正らしい行。行と規則の組み合わせごとに、1件。必要な項目がない規則は、何も見つけない。
    """
    found: dict[str, set[int]] = {
        "RAPID": _bursts(payments, RAPID_COUNT, RAPID_WINDOW),
        "DECLINES": _bursts(
            [payment for payment in payments if payment.declined], DECLINE_COUNT, DECLINE_WINDOW
        ),
        "SHARED_DEVICE": _shared(payments, "device", DEVICE_CUSTOMERS),
        "SHARED_NETWORK": _shared(payments, "network", NETWORK_CUSTOMERS),
        "DOUBLE": set(),
        "OUTLIER": set(),
    }
    last: dict[tuple, datetime] = {}
    for payment in sorted((p for p in payments if p.at and p.payer and p.amount), key=lambda p: p.at):
        key = (payment.payer, payment.merchant, payment.amount)
        if key in last and payment.at - last[key] <= DOUBLE_WINDOW:
            found["DOUBLE"].add(payment.row)
        last[key] = payment.at
    amounts = [payment.amount for payment in payments if payment.amount]
    if len(amounts) >= OUTLIER_ROWS:
        # Far above the usual amount, and among the few largest of the file: in a file of large
        # amounts, "twenty times the middle one" alone would name thousands.
        # ふつうの金額よりはるかに大きく、しかもファイルの中で最も大きい少数に入るもの。金額の大きい
        # ファイルでは、「真ん中の金額の 20 倍」だけだと、何千件も挙がってしまう。
        floor = max(median(amounts) * OUTLIER_TIMES, sorted(amounts)[-max(1, len(amounts) // OUTLIER_SHARE)])
        found["OUTLIER"] = {p.row for p in payments if p.amount and p.amount >= floor}
    return [Finding(code, "suspected", row) for code in SUSPECTED for row in sorted(found[code])]
