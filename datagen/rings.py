"""Five labelled fraud rings, each linked in a different way.

A ring is a set of transactions that look unrelated one by one, and are connected only through
something they share: devices, a subnet, a card range, a receiving account, a merchant.
Detection that relies on a single kind of link will miss some of them. That is the point.

正解ラベルつきの不正グループ5つ。それぞれ、つながり方が違う。

不正グループとは、1件ずつ見ると無関係に見え、共有しているもの（端末、サブネット、
カード番号の範囲、受け取り口座、加盟店）だけでつながっている取引の集まり。
1種類のつながりだけに頼る検出は、どれかを見逃す。それがねらい。
"""

import numpy as np
import pandas as pd
from faker import Faker

from datagen.config import GenConfig
from datagen.entities import RING_BIN_RANGE, build_customers, make_pan, new_device, random_ip, random_subnet
from datagen.transactions import proto_frame

PATTERNS = {
    "R1": "Device farm: a few devices shared by many cards across several merchants",
    "R2": "Card testing: small amounts, similar device fingerprints, one subnet, adjacent BINs, 30 minutes",
    "R3": "Mule accounts: unrelated customers sending money to the same few receiving accounts",
    "R4": "Merchant collusion: one merchant, a handful of devices, many cards, high amounts",
    "R5": "Low and slow: spread over weeks, linked by one subnet and look-alike contact details",
}


def _home_ip(who: pd.DataFrame) -> np.ndarray:
    return (who["home_subnet"] + "." + who["home_host"].astype(str)).to_numpy()


def _pick_merchants(merchants: pd.DataFrame, cfg: GenConfig, rng: np.random.Generator, n: int) -> np.ndarray:
    usable = merchants.loc[
        ~merchants["merchant_id"].isin([cfg.spike_merchant, cfg.abuse_merchant]), "merchant_id"
    ]
    return rng.choice(usable.to_numpy(), min(n, len(usable)), replace=False)


def _spread(values: np.ndarray, n: int, rng: np.random.Generator) -> np.ndarray:
    """Use every value at least once (when n allows), in random order.

    値をそれぞれ最低1回は使い（n が足りれば）、順番はランダムにする。
    """
    return rng.permutation(np.resize(values, n))


def ring_r1(cfg, rng, fake, merchants, taken):
    n = cfg.ring_sizes["R1"]
    cards = build_customers(rng, fake, taken=taken, n=max(6, n * 2 // 5))
    farm = np.array([new_device(rng) for _ in range(8)], dtype=object)
    subnets = [random_subnet(rng) for _ in range(3)]
    rows = proto_frame(
        n,
        sec=rng.integers(216 * 3600, 288 * 3600, n),  # three days / 3日間
        amount=np.round(rng.uniform(2_000, 40_000, n), 2),
        method="card",
        customer_ref=_spread(cards["customer_ref"].to_numpy(), n, rng),
        merchant_id=_spread(_pick_merchants(merchants, cfg, rng, 12), n, rng),
        device=rng.choice(farm, n),
        ip=[random_ip(rng, subnets[i % 3]) for i in range(n)],
    )
    return rows, cards


def ring_r2(cfg, rng, fake, merchants, taken):
    """The ring behind the first sample query: 340 alerts, 18 merchants, the last 30 minutes.

    質問例1の題材になるグループ: アラート 340 件、加盟店 18、直近 30 分。
    """
    n = cfg.ring_sizes["R2"]
    # Each stolen card is tried twice
    # 盗んだカードを2回ずつ試す
    cards = build_customers(rng, fake, taken=taken, n=n // 2)
    first_account = int(rng.integers(10**8, 9 * 10**8))
    cards["pan"] = [make_pan(rng, RING_BIN_RANGE[i % 3], first_account + i * 7) for i in range(len(cards))]
    # Fingerprints that differ only in the last 8 characters
    # 末尾8文字だけが違う指紋
    family = new_device(rng)[:24]
    devices = np.array([family + new_device(rng)[:8] for _ in range(12)], dtype=object)
    subnet = random_subnet(rng)
    end = cfg.hours * 3600
    rows = proto_frame(
        n,
        sec=rng.integers(end - 1800, end, n),
        amount=np.round(rng.uniform(1, 200, n), 2),
        method="card",
        customer_ref=np.tile(cards["customer_ref"].to_numpy(), 2)[:n],
        merchant_id=_spread(_pick_merchants(merchants, cfg, rng, 18), n, rng),
        device=rng.choice(devices, n),
        ip=[random_ip(rng, subnet) for _ in range(n)],
    )
    return rows, cards


def ring_r3(cfg, rng, fake, merchants, taken, beneficiaries):
    n = cfg.ring_sizes["R3"]
    victims = build_customers(rng, fake, taken=taken, n=max(6, n * 3 // 5))
    who = victims.iloc[_spread(np.arange(len(victims)), n, rng)]
    mules = rng.choice(beneficiaries, 3, replace=False)
    taken_over_device = rng.random(n) < 0.7
    taken_over_ip = rng.random(n) < 0.6
    rows = proto_frame(
        n,
        sec=rng.integers(400 * 3600, 520 * 3600, n),  # five days / 5日間
        amount=np.round(rng.uniform(20_000, 200_000, n), 2),
        txn_type="transfer",
        method=rng.choice(["upi", "netbanking"], n),
        customer_ref=who["customer_ref"].to_numpy(),
        merchant_id=rng.choice(_pick_merchants(merchants, cfg, rng, 4), n),
        device=np.where(taken_over_device, [new_device(rng) for _ in range(n)], who["device_a"].to_numpy()),
        ip=np.where(taken_over_ip, [random_ip(rng) for _ in range(n)], _home_ip(who)),
        beneficiary=rng.choice(mules, n),
    )
    return rows, victims


def ring_r4(cfg, rng, fake, merchants, taken):
    n = cfg.ring_sizes["R4"]
    cards = build_customers(rng, fake, taken=taken, n=max(6, n * 3 // 5))
    devices = np.array([new_device(rng) for _ in range(5)], dtype=object)
    subnets = [random_subnet(rng) for _ in range(2)]
    small_merchants = merchants.sort_values("weight").head(max(5, len(merchants) // 4))
    rows = proto_frame(
        n,
        sec=rng.integers(580 * 3600, 628 * 3600, n),  # two days / 2日間
        amount=np.round(rng.uniform(30_000, 150_000, n), 2),
        method="card",
        customer_ref=_spread(cards["customer_ref"].to_numpy(), n, rng),
        merchant_id=_pick_merchants(small_merchants, cfg, rng, 1)[0],
        device=rng.choice(devices, n),
        ip=[random_ip(rng, subnets[i % 2]) for i in range(n)],
    )
    return rows, cards


def ring_r5(cfg, rng, fake, merchants, taken):
    n = cfg.ring_sizes["R5"]
    accounts = build_customers(rng, fake, taken=taken, n=max(6, n // 3))
    # Look-alike contact details and one shared subnet; every account keeps its own device.
    # よく似た連絡先と、1つの共有サブネット。端末は口座ごとに別。
    phone_block = f"+91{rng.integers(6, 10)}{rng.integers(10**5, 10**6)}"
    mailbox = f"{fake.last_name().lower()}.trading"
    accounts["phone"] = [f"{phone_block}{i:03d}" for i in range(len(accounts))]
    accounts["email"] = [f"{mailbox}{i:02d}@mail.example" for i in range(len(accounts))]
    accounts["home_subnet"] = random_subnet(rng)
    who = accounts.iloc[_spread(np.arange(len(accounts)), n, rng)]
    rows = proto_frame(
        n,
        sec=rng.integers(120 * 3600, 600 * 3600, n),  # twenty days / 20 日間
        amount=np.round(rng.uniform(5_000, 30_000, n), 2),
        method=rng.choice(["card", "upi"], n),
        customer_ref=who["customer_ref"].to_numpy(),
        merchant_id=rng.choice(_pick_merchants(merchants, cfg, rng, 10), n),
        device=who["device_a"].to_numpy(),
        ip=_home_ip(who),
    )
    return rows, accounts


def make_rings(
    cfg: GenConfig,
    rng: np.random.Generator,
    fake: Faker,
    merchants: pd.DataFrame,
    beneficiaries: np.ndarray,
    taken: set[str],
) -> tuple[pd.DataFrame, pd.DataFrame]:
    """All ring transactions, and the customers (cards, accounts) they use.

    全グループの取引と、それが使う顧客（カード、口座）。
    """
    built = {
        "R1": ring_r1(cfg, rng, fake, merchants, taken),
        "R2": ring_r2(cfg, rng, fake, merchants, taken),
        "R3": ring_r3(cfg, rng, fake, merchants, taken, beneficiaries),
        "R4": ring_r4(cfg, rng, fake, merchants, taken),
        "R5": ring_r5(cfg, rng, fake, merchants, taken),
    }
    rows = []
    for ring_id, (ring_rows, _) in built.items():
        ring_rows["gt_fraud"] = 1
        ring_rows["gt_ring_id"] = ring_id
        rows.append(ring_rows)
    return pd.concat(rows, ignore_index=True), pd.concat([c for _, c in built.values()], ignore_index=True)
