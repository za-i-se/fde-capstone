"""Ring detection: customers joined by conspicuous links.

Most sharing is ordinary. A household shares a phone, an office shares a network, a popular
receiving account is paid by several people. Joining alerts by everything they share glues
thousands of unrelated customers into one lump, and reports the office as a ring. So only links
that ordinary customers do not produce are used:

    shared_device      one device used by 4 or more customers within 7 days
    mule_beneficiary   one receiving account that 10 or more customers sent transfers to in 7 days
    declines_burst     20 or more declined payments from one subnet within 30 minutes
    contact_family     5 or more customers with look-alike email addresses or phone numbers
    device_family      3 or more devices whose fingerprints start alike

Customers who share such a link are joined; joined groups that touch are merged (connected
components). A group of 5 or more customers is reported as a ring. All transactions are looked
at, not only alerted ones: a ring that stays below the alert threshold is still linked.

Everything here works on tokens, counts and times. No clear value, no LLM.

The whole history is recomputed on each run, which is fine for tens of thousands of transactions.
At production volume the links would be maintained incrementally, or in a graph database.

不正グループの検出: 目立つつながりで結ばれた顧客。

共有のほとんどは、ふつうのこと。家族は電話を共有し、オフィスはネットワークを共有し、人気のある
受け取り口座には何人もが送金する。アラートを「共有しているもの全部」でつなぐと、無関係な数千人が
1つのかたまりになり、オフィスが不正グループとして報告されてしまう。そこで、ふつうの顧客には
起きないつながりだけを使う（上の5種類）。

そういうつながりを共有する顧客をつなぎ、触れ合うまとまりを1つにする（連結成分）。
顧客が 5 人以上のまとまりを、不正グループとして報告する。見るのは、アラートになった取引だけでなく、
すべての取引。アラートのしきい値の下に留まるグループも、つながりは見える。

ここで扱うのは、トークン、件数、時刻だけ。平文の値も、LLM も使わない。

実行のたびに、履歴全体を計算し直す。数万件の取引なら問題ない。本番の量では、つながりを
増えた分だけ更新するか、グラフ DB に置く。
"""

import hashlib
from collections import defaultdict, deque
from dataclasses import dataclass, field
from datetime import datetime, timedelta

from riskcopilot.scoring.rules import (
    CARD_TESTING_DECLINES,
    CARD_TESTING_WINDOW_MINUTES,
    SHARED_DEVICE_CUSTOMERS,
    SHARED_DEVICE_WINDOW_DAYS,
)

# The thresholds of the five links. Device sharing and the decline burst use the numbers of the
# scoring rules; policy POL-012 states all of them, and a test keeps code and policy equal.
# 5種類のつながりのしきい値。端末の使い回しと拒否の集中は、採点のルールと同じ数字を使う。
# ポリシー POL-012 がすべてを定めていて、テストで、コードとポリシーが等しいことを保つ。
MULE_RING_SENDERS = 10
MULE_RING_WINDOW_DAYS = 7
CONTACT_FAMILY_CUSTOMERS = 5
DEVICE_FAMILY_DEVICES = 3
MIN_RING_CUSTOMERS = 5


@dataclass(frozen=True)
class Txn:
    """The part of a stored transaction that ring detection looks at. Tokens, IDs and numbers only.

    保存されている取引のうち、不正グループの検出が見る部分。トークン、ID、数字だけ。
    """

    txn_id: str
    occurred_at: datetime
    customer_ref: str
    merchant_id: str
    txn_type: str
    amount: float
    card_bin: str | None = None
    device_token: str | None = None
    device_family_token: str | None = None
    subnet_token: str | None = None
    beneficiary_token: str | None = None
    email_stem_token: str | None = None
    phone_block_token: str | None = None
    alerted: bool = False


@dataclass
class Link:
    """One conspicuous link: its kind, the token that is shared, and what it joins.

    目立つつながり1つ: 種類、共有されているトークン、それが結んでいるもの。
    """

    kind: str
    token: str
    customers: set[str]
    txn_ids: set[str]
    first_seen: datetime
    detail: dict = field(default_factory=dict)


@dataclass
class Ring:
    """A detected ring: its links, members and transactions.

    検出した不正グループ: つながり、メンバー、取引。
    """

    ring_id: str
    links: list[Link]
    customers: set[str]
    txn_ids: set[str]


def _most_in_window(events: list[tuple[datetime, str]], window: timedelta) -> int:
    """The largest number of distinct values seen within any stretch of `window`.

    In: (time, value) pairs. Example: customers of one device; the answer is how many different
    customers used it within the busiest 7 days.

    どの `window` の幅を取っても、その中に現れた別々の値の数の最大。

    入力:（時刻、値）の組。例: 1台の端末を使った顧客。答えは、いちばん多かった 7 日間に、
    何人の別々の顧客が使ったか。
    """
    best = 0
    recent: deque[tuple[datetime, str]] = deque()
    counts: dict[str, int] = defaultdict(int)
    for when, value in sorted(events):
        recent.append((when, value))
        counts[value] += 1
        while recent[0][0] < when - window:
            _, old = recent.popleft()
            counts[old] -= 1
            if not counts[old]:
                del counts[old]
        best = max(best, len(counts))
    return best


def find_links(transactions: list[Txn], declines: list[tuple[datetime, str]]) -> list[Link]:
    """Find every conspicuous link in the transactions and the declined payments.

    In: the transactions, and the declined payments as (time, subnet token).
    Out: the links, each with the customers and transactions it joins.

    取引と、拒否された支払いの中から、目立つつながりをすべて見つける。

    入力: 取引と、拒否された支払い（時刻、サブネットのトークン）。
    出力: つながり。それぞれが結んでいる顧客と取引を持つ。
    """
    links: list[Link] = []

    def group(key) -> dict[str, list[Txn]]:
        """The transactions by the value of one of their tokens (transactions without it are left out).

        取引を、あるトークンの値ごとにまとめる（そのトークンのない取引は除く）。
        """
        groups: dict[str, list[Txn]] = defaultdict(list)
        for txn in transactions:
            if key(txn):
                groups[key(txn)].append(txn)
        return groups

    def link(kind: str, token: str, txns: list[Txn], **detail) -> None:
        """Record one link over the given transactions.

        渡した取引についての、つながりを1つ記録する。
        """
        links.append(
            Link(
                kind,
                token,
                {t.customer_ref for t in txns},
                {t.txn_id for t in txns},
                min(t.occurred_at for t in txns),
                detail,
            )
        )

    for token, txns in group(lambda t: t.device_token).items():
        if len({t.customer_ref for t in txns}) >= SHARED_DEVICE_CUSTOMERS:
            window = timedelta(days=SHARED_DEVICE_WINDOW_DAYS)
            most = _most_in_window([(t.occurred_at, t.customer_ref) for t in txns], window)
            if most >= SHARED_DEVICE_CUSTOMERS:
                link("shared_device", token, txns, customers_in_7_days=most)

    transfers = group(lambda t: t.beneficiary_token if t.txn_type == "transfer" else None)
    for token, txns in transfers.items():
        if len({t.customer_ref for t in txns}) >= MULE_RING_SENDERS:
            window = timedelta(days=MULE_RING_WINDOW_DAYS)
            most = _most_in_window([(t.occurred_at, t.customer_ref) for t in txns], window)
            if most >= MULE_RING_SENDERS:
                link("mule_beneficiary", token, txns, senders_in_7_days=most)

    for kind, key in (("email", lambda t: t.email_stem_token), ("phone", lambda t: t.phone_block_token)):
        for token, txns in group(key).items():
            customers = len({t.customer_ref for t in txns})
            if customers >= CONTACT_FAMILY_CUSTOMERS:
                link("contact_family", token, txns, look_alike=kind, customers=customers)

    for token, txns in group(lambda t: t.device_family_token).items():
        devices = len({t.device_token for t in txns})
        if devices >= DEVICE_FAMILY_DEVICES:
            link("device_family", token, txns, devices=devices)

    by_subnet = group(lambda t: t.subnet_token)
    window = timedelta(minutes=CARD_TESTING_WINDOW_MINUTES)
    declined: dict[str, list[datetime]] = defaultdict(list)
    for when, subnet in declines:
        if subnet:
            declined[subnet].append(when)
    for subnet, times in declined.items():
        times.sort()
        start, peak, first, last = 0, 0, None, None
        for index, when in enumerate(times):
            while times[start] < when - window:
                start += 1
            if index - start + 1 >= CARD_TESTING_DECLINES:
                first, last = first or times[start], when
            peak = max(peak, index - start + 1)
        if first is None:
            continue
        # The transactions from that subnet around the burst.
        # その集中の前後に、そのサブネットから来た取引。
        during = [t for t in by_subnet.get(subnet, []) if first - window <= t.occurred_at <= last + window]
        if during:
            link("declines_burst", subnet, during, declines_in_30_minutes=peak)
    return links


def find_rings(transactions: list[Txn], declines: list[tuple[datetime, str]]) -> list[Ring]:
    """Join customers through the conspicuous links and return the groups of 5 or more as rings.

    A ring's ID is derived from its earliest link, so that running again on more data gives the
    same ring the same ID.

    目立つつながりで顧客を結び、5 人以上のまとまりを不正グループとして返す。

    グループの ID は、いちばん早くできたつながりから作る。データが増えたあとにもう一度実行しても、
    同じグループは同じ ID になる。
    """
    links = find_links(transactions, declines)
    parent: dict[str, str] = {}

    def root(node: str) -> str:
        """The representative of the group a node belongs to (union-find with path halving).

        ノードが属するまとまりの代表（union-find。経路を半分に縮める）。
        """
        parent.setdefault(node, node)
        while parent[node] != node:
            parent[node] = parent[parent[node]]
            node = parent[node]
        return node

    for index, found in enumerate(links):
        for customer in found.customers:
            parent[root(f"customer:{customer}")] = root(f"link:{index}")

    grouped: dict[str, list[Link]] = defaultdict(list)
    for index, found in enumerate(links):
        grouped[root(f"link:{index}")].append(found)

    rings = []
    for members in grouped.values():
        customers = set().union(*(m.customers for m in members))
        if len(customers) < MIN_RING_CUSTOMERS:
            continue
        members.sort(key=lambda m: (m.first_seen, m.kind, m.token))
        anchor = members[0]
        digest = hashlib.sha256(f"{anchor.kind}:{anchor.token}".encode()).hexdigest()[:10]
        rings.append(Ring(f"RING-{digest}", members, customers, set().union(*(m.txn_ids for m in members))))
    return sorted(rings, key=lambda ring: ring.ring_id)
