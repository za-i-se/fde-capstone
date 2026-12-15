"""The sale-day traffic and the comparison with the control of the bad-release drill.

悪いリリースの訓練の、セール日の取引と、対照との比較。
"""

from datetime import UTC, datetime, timedelta

from datagen.sale_day import APART_MINUTES, PRICES, sale_day
from scripts import release_drill

START = datetime(2026, 12, 1, 9, 0, tzinfo=UTC)


def purchase(txn_id: str, customer: str, method: str = "card", kind: str = "purchase") -> dict:
    """One event of the dataset, as far as the sale day looks at it. / データセットのイベント1件。"""
    return {
        "txn_id": txn_id,
        "customer_ref": customer,
        "payment_method": method,
        "txn_kind": kind,
        "occurred_at": "2026-11-20T10:00:00+00:00",
        "amount": "120.00",
        "refund_of": None,
    }


def test_sale_day_is_two_purchases_at_one_price_by_good_card_customers_only():
    """Fraudulent, refunding and non-card customers are left out; each of the others buys twice.

    不正の顧客、返金だけの顧客、カード以外の顧客は入らない。ほかの顧客は、それぞれ2回買う。
    """
    events = [
        purchase("T-1", "CUST-GOOD-1"),
        purchase("T-2", "CUST-FRAUD"),
        purchase("T-3", "CUST-UPI", method="upi"),
        purchase("T-4", "CUST-REFUND", kind="refund"),
        purchase("T-5", "CUST-GOOD-2"),
    ]

    made = sale_day(events, {"T-2"}, START)

    assert {event["customer_ref"] for event in made} == {"CUST-GOOD-1", "CUST-GOOD-2"}
    assert len(made) == 4 and made == sorted(made, key=lambda event: event["occurred_at"])
    for customer in ("CUST-GOOD-1", "CUST-GOOD-2"):
        first, second = (event for event in made if event["customer_ref"] == customer)
        apart = datetime.fromisoformat(second["occurred_at"]) - datetime.fromisoformat(first["occurred_at"])
        assert first["amount"] == second["amount"] and first["amount"] in PRICES
        assert timedelta(minutes=APART_MINUTES[0]) <= apart <= timedelta(minutes=APART_MINUTES[1])
        assert datetime.fromisoformat(first["occurred_at"]) >= START


def test_sale_day_is_the_same_every_time():
    """The same input gives the same purchases, so the gate and the drill see one and the same day.

    同じ入力からは、同じ購入ができる。だから、ゲートと訓練は、同じ1日を見る。
    """
    events = [purchase(f"T-{number}", f"CUST-{number}") for number in range(50)]

    assert sale_day(events, set(), START) == sale_day(events, set(), START)
    assert len(sale_day(events, set(), START, customers=10)) == 20


def test_recovery_is_called_equal_only_when_every_table_is():
    """One different row in one table is enough for "not equal"; alerts on sale purchases are counted.

    1つの表の1行が違えば「一致しない」。セールの購入に付いたアラートは、数える。
    """
    control = {
        "scores": [("T-1", "none"), ("S-0000-1", "none")],
        "alerts": [("T-9", "high", "CUST-9")],
        "cases": [("CUST-9", "open", 1)],
        "rings": [],
    }
    live = control | {"alerts": [("S-0000-1", "high", "CUST-1"), ("T-9", "high", "CUST-9")]}

    same = release_drill.compared(control, control, {"T-9"})
    different = release_drill.compared(live, control, {"T-9"})

    assert same["everything_equal"] and same["alerts_on_sale_purchases"] == 0 and same["alerts_on_fraud"] == 1
    assert (
        not different["everything_equal"]
        and not different["alerts"]["equal"]
        and different["scores"]["equal"]
    )
    assert different["alerts_on_sale_purchases"] == 1
