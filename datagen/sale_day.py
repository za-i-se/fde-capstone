"""A sale day: good customers who buy the same-priced item twice within the hour.

The labelled dataset has ordinary days only. On a sale day people come back for a second item at
the same price, minutes apart, and nothing about it is fraud. A scoring change can look harmless
on ordinary days and raise an alert on every one of these second purchases. This slice exists so
that the quality gate sees such a day (it was added after the bad-release drill, ADR 0029), and
the drill itself uses it as its traffic.

Every transaction made here is a good one by construction: its label is "not fraud".

セール日: 正常な顧客が、同じ値段の商品を1時間のうちに2回買う。

ラベルつきのデータセットには、ふだんの日しかない。セール日には、人は同じ値段の2つめの商品を、数十分あとに
買いに戻る。これは不正ではない。採点の変更は、ふだんの日には無害に見えても、この2回めの購入のすべてを
アラートにすることがある。このデータは、品質ゲートにそういう日を見せるためにある（悪いリリースの訓練の
あとで足した。ADR 0029）。訓練そのものも、これを取引として使う。

ここで作る取引は、作り方からして、すべて正常な取引である: ラベルは「不正ではない」。
"""

import random
from datetime import datetime, timedelta

# Prices of the sale and how far apart a customer's two purchases are, in minutes.
# セールの値段と、1人の顧客の2回の購入の間隔（分）。
PRICES = ("499.00", "999.00", "1499.00")
APART_MINUTES = (12, 55)
HOURS = 4


def sale_day(
    events: list[dict], fraud: set[str], start: datetime, customers: int = 400, seed: int = 7
) -> list[dict]:
    """Two purchases at one price for each of `customers` good card customers, in time order.

    In: transaction events as ingestion publishes them (dicts), the IDs of the fraudulent ones,
    and when the sale begins. The customers are the first `customers` that have a good card
    purchase; each buys once in the sale's four hours and again 12 to 55 minutes later.
    Out: 2 x `customers` events with IDs "S-0000-0", "S-0000-1", ...

    `customers` 人の正常なカードの顧客それぞれについて、同じ値段の購入を2件。時刻の順に返す。

    入力: 取り込みが出す形の取引のイベント（辞書）、不正な取引の ID、セールが始まる時刻。
    顧客は、正常なカードの購入がある最初の `customers` 人。それぞれ、セールの4時間のうちに1回買い、
    12〜55 分後にもう1回買う。出力: 2 x `customers` 件のイベント。ID は "S-0000-0"、"S-0000-1"、…。
    """
    chooser = random.Random(seed)  # noqa: S311 - test data, not a secret
    first_purchase: dict[str, dict] = {}
    for event in events:
        good = event["txn_id"] not in fraud and event["txn_kind"] == "purchase"
        if good and event["payment_method"] == "card":
            first_purchase.setdefault(event["customer_ref"], event)
    made = []
    for number, base in enumerate(list(first_purchase.values())[:customers]):
        first = start + timedelta(seconds=chooser.randint(0, HOURS * 3600))
        second = first + timedelta(minutes=chooser.randint(*APART_MINUTES))
        price = chooser.choice(PRICES)
        for which, at in enumerate((first, second)):
            made.append(
                base
                | {"txn_id": f"S-{number:04d}-{which}", "occurred_at": at.isoformat(), "amount": price}
                | {"refund_of": None}
            )
    return sorted(made, key=lambda event: (event["occurred_at"], event["txn_id"]))
