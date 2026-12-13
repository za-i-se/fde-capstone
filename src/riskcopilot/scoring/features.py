"""Features: what is known about a transaction at the moment it arrives.

`FeatureState` keeps a short history per customer, device, subnet, receiving account and card
range. For each transaction it answers questions such as "how many customers used this device in
the last seven days?". Two calls, always in this order:

    features = state.features(event)   # looks only at what came BEFORE this event
    state.observe(event)               # then adds the event to the history

Keeping the two apart is what makes the features honest: a transaction is never described with
knowledge of itself or of the future. Training passes the past transactions through this same
class in time order, so the model learns from exactly what the worker will see.

Everything is computed from tokens and numbers. No clear value is needed, or available.

The history lives in the memory of one worker. After a restart it is rebuilt from the database
(history.py). With several workers it would have to move to a shared store.

特徴量: 取引が届いた時点で、その取引について分かっていること。

`FeatureState` は、顧客・端末・サブネット・受け取り口座・カードの範囲ごとに、短い履歴を持つ。
取引ごとに、「この端末を直近 7 日に何人の顧客が使ったか」といった問いに答える。
呼び出しは2つで、必ずこの順番:

    features = state.features(event)   # このイベントより「前」のことだけを見る
    state.observe(event)               # そのあとで、このイベントを履歴に足す

この2つを分けているから、特徴量がごまかしのないものになる: 取引を、その取引自身や未来の情報で
説明することがない。訓練でも、過去の取引を時刻の順にこの同じクラスに通すので、モデルは、
ワーカーが実際に見るものとまったく同じものから学ぶ。

計算には、トークンと数字だけを使う。平文の値は要らないし、そもそも手に入らない。

履歴は、1つのワーカーのメモリにある。再起動のあとは、データベースから作り直す（history.py）。
ワーカーを複数にするなら、共有の置き場に移す必要がある。
"""

import bisect
import math
from collections import defaultdict, deque

from riskcopilot.models import TransactionEvent
from riskcopilot.scoring.rules import (
    CARD_TESTING_WINDOW_MINUTES,
    MULE_WINDOW_DAYS,
    REPEAT_AMOUNT_MINUTES,
    SHARED_DEVICE_WINDOW_DAYS,
)

DAY = 86_400.0
DEVICE_WINDOW = SHARED_DEVICE_WINDOW_DAYS * DAY
BENEFICIARY_WINDOW = MULE_WINDOW_DAYS * DAY
SUBNET_WINDOW = DAY
SHORT_WINDOW = CARD_TESTING_WINDOW_MINUTES * 60.0
REPEAT_WINDOW = REPEAT_AMOUNT_MINUTES * 60.0
PRIOR_TXNS_CAP = 20


class DeclineHistory:
    """Declined payments by device and by subnet, for the card-testing features.

    Declines are not transactions; they come from the gateway log. They are loaded when the worker
    starts (history.py).

    拒否された支払いを、端末ごと・サブネットごとに持つ。カードテストの特徴量に使う。

    拒否は取引ではなく、ゲートウェイのログにある。ワーカーの起動のときに読み込む（history.py）。
    """

    def __init__(self) -> None:
        """Start with no declines.

        拒否が1件もない状態で始める。
        """
        self._by_device: dict[str, list[float]] = defaultdict(list)
        self._by_subnet: dict[str, list[float]] = defaultdict(list)

    def add(self, at: float, device: str | None, subnet: str | None) -> None:
        """Record one declined payment at time `at` (seconds since the epoch).

        時刻 `at`（エポックからの秒）の拒否を1件、記録する。
        """
        if device:
            bisect.insort(self._by_device[device], at)
        if subnet:
            bisect.insort(self._by_subnet[subnet], at)

    def count(self, device: str | None, subnet: str | None, since: float, before: float) -> tuple[int, int]:
        """How many declines the device and the subnet had from `since` up to, not including, `before`.

        端末とサブネットに、`since` から `before` の直前までに、拒否が何件あったか。
        """
        return (
            _in_window(self._by_device.get(device or "", []), since, before),
            _in_window(self._by_subnet.get(subnet or "", []), since, before),
        )


def _in_window(times: list[float], since: float, before: float) -> int:
    """How many of the sorted `times` lie in [since, before).

    並べ替え済みの `times` のうち、[since, before) に入るものの数。
    """
    return bisect.bisect_left(times, before) - bisect.bisect_left(times, since)


class _Customer:
    """What is remembered about one customer.

    顧客1人について覚えておくこと。
    """

    __slots__ = ("amount_sum", "beneficiaries", "devices", "recent", "subnets", "txns")

    def __init__(self) -> None:
        """Start with an empty history.

        空の履歴で始める。
        """
        self.txns = 0
        self.amount_sum = 0.0
        self.devices: set[str] = set()
        self.subnets: set[str] = set()
        self.beneficiaries: set[str] = set()
        self.recent: deque[tuple[float, float]] = deque()


class FeatureState:
    """The history needed to describe the next transaction, and the features computed from it.

    次の取引を説明するのに必要な履歴と、そこから計算する特徴量。
    """

    def __init__(self, declines: DeclineHistory | None = None) -> None:
        """Start with an empty history and, optionally, the known declined payments.

        空の履歴で始める。分かっている拒否があれば、それも受け取る。
        """
        self._declines = declines or DeclineHistory()
        self._customers: dict[str, _Customer] = defaultdict(_Customer)
        # Per key, a queue of (time, customer, card) or (time, customer) in arrival order.
        # キーごとに、（時刻、顧客、カード）または（時刻、顧客）を、届いた順に並べた待ち行列。
        self._devices: dict[str, deque] = defaultdict(deque)
        self._subnets: dict[str, deque] = defaultdict(deque)
        self._beneficiaries: dict[str, deque] = defaultdict(deque)
        self._bins: dict[str, deque] = defaultdict(deque)

    def features(self, event: TransactionEvent) -> dict[str, float]:
        """The features of `event`, from the history before it. The history is not changed.

        Out: a dict of numbers. Counts of "customers" include the customer of this event, so a
        device nobody else used has `device_customers_7d` of 1.

        `event` の特徴量を、それより前の履歴から作る。履歴は変えない。

        出力: 数字の辞書。「顧客の数」には、このイベントの顧客自身も含める。だから、ほかの誰も
        使っていない端末の `device_customers_7d` は 1 になる。
        """
        at = event.occurred_at.timestamp()
        amount = float(event.amount)
        customer = self._customers.get(event.customer_ref) or _Customer()
        device = _recent(self._devices.get(event.device_token or ""), at - DEVICE_WINDOW)
        subnet = _recent(self._subnets.get(event.subnet_token or ""), at - SUBNET_WINDOW)
        beneficiary = _recent(self._beneficiaries.get(event.beneficiary_token or ""), at - BENEFICIARY_WINDOW)
        card_range = _recent(self._bins.get(event.card_bin or ""), at - SHORT_WINDOW)
        device_declines, subnet_declines = self._declines.count(
            event.device_token, event.subnet_token, at - SHORT_WINDOW, at
        )

        known = customer.txns > 0
        new_device = float(known and event.device_token not in customer.devices)
        new_subnet = float(known and event.subnet_token not in customer.subnets)
        new_beneficiary = float(
            event.beneficiary_token is not None and event.beneficiary_token not in customer.beneficiaries
        )
        moves_money_out = float(event.txn_type in ("transfer", "cash_out"))
        log_amount = math.log1p(amount)
        usual = customer.amount_sum / customer.txns if known else amount
        device_customers = len({who for _, who, _ in device} | {event.customer_ref})
        beneficiary_senders = (
            len({who for _, who in beneficiary} | {event.customer_ref}) if event.beneficiary_token else 0
        )
        subnet_customers = len({who for _, who in subnet} | {event.customer_ref})
        return {
            "log_amount": log_amount,
            "is_transfer": float(event.txn_type == "transfer"),
            "is_cash_out": float(event.txn_type == "cash_out"),
            "is_payment": float(event.txn_type == "payment"),
            "is_refund": float(event.txn_kind == "refund"),
            "customer_prior_txns": float(min(customer.txns, PRIOR_TXNS_CAP)),
            "first_txn": float(not known),
            "new_device": new_device,
            "new_subnet": new_subnet,
            "new_beneficiary": new_beneficiary,
            "same_amount_10m": float(
                any(when >= at - REPEAT_WINDOW and paid == amount for when, paid in customer.recent)
            ),
            "log_amount_ratio": math.log1p(min(amount / usual if usual > 0 else 1.0, 10_000.0)),
            "device_customers_7d": float(device_customers),
            "log_device_customers_7d": math.log1p(device_customers),
            "log_device_cards_7d": math.log1p(len({card for _, _, card in device if card})),
            "subnet_customers_24h": float(subnet_customers),
            "log_subnet_customers_24h": math.log1p(subnet_customers),
            "log_subnet_txns_30m": math.log1p(sum(1 for when, _ in subnet if when >= at - SHORT_WINDOW)),
            "beneficiary_senders_7d": float(beneficiary_senders),
            "log_beneficiary_senders_7d": math.log1p(beneficiary_senders),
            "log_card_range_txns_30m": math.log1p(len(card_range)),
            "device_declines_30m": float(device_declines),
            "subnet_declines_30m": float(subnet_declines),
            "log_device_declines_30m": math.log1p(device_declines),
            "log_subnet_declines_30m": math.log1p(subnet_declines),
            "out_new_beneficiary_amount": moves_money_out * new_beneficiary * log_amount,
            "new_device_amount": new_device * log_amount,
            "new_subnet_amount": new_subnet * log_amount,
        }

    def observe(self, event: TransactionEvent) -> None:
        """Add `event` to the history, and drop what has become too old to matter.

        `event` を履歴に足し、古くなって意味のなくなったものを捨てる。
        """
        at = event.occurred_at.timestamp()
        amount = float(event.amount)
        customer = self._customers[event.customer_ref]
        customer.txns += 1
        customer.amount_sum += amount
        customer.recent.append((at, amount))
        _drop_old(customer.recent, at - REPEAT_WINDOW)
        if event.device_token:
            customer.devices.add(event.device_token)
            _push(
                self._devices[event.device_token], (at, event.customer_ref, event.card_token), DEVICE_WINDOW
            )
        if event.subnet_token:
            customer.subnets.add(event.subnet_token)
            _push(self._subnets[event.subnet_token], (at, event.customer_ref), SUBNET_WINDOW)
        if event.beneficiary_token:
            customer.beneficiaries.add(event.beneficiary_token)
            _push(self._beneficiaries[event.beneficiary_token], (at, event.customer_ref), BENEFICIARY_WINDOW)
        if event.card_bin:
            _push(self._bins[event.card_bin], (at, event.customer_ref), SHORT_WINDOW)


def _recent(queue: deque | None, since: float) -> list[tuple]:
    """The entries of a queue that are not older than `since` (an absent queue has none).

    待ち行列の中で、`since` より古くないもの（待ち行列がなければ、何もない）。
    """
    return [entry for entry in queue if entry[0] >= since] if queue else []


def _drop_old(queue: deque, since: float) -> None:
    """Remove the entries at the front of a queue that are older than `since`.

    待ち行列の先頭から、`since` より古いものを取り除く。
    """
    while queue and queue[0][0] < since:
        queue.popleft()


def _push(queue: deque, entry: tuple, window: float) -> None:
    """Append an entry and drop the ones that have fallen out of the window ending at its time.

    1件を末尾に足し、その時刻を終わりとする期間から外れたものを捨てる。
    """
    queue.append(entry)
    _drop_old(queue, entry[0] - window)
