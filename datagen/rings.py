"""Five labelled fraud rings, each linked in a different way.

A ring is a set of transactions that look unrelated one by one, and are connected only through
something they share: devices, a subnet, a card range, a receiving account, a merchant.
Detection that relies on a single kind of link will miss some of them. That is the point.

正解ラベルつきの不正グループ5つ。それぞれ、つながり方が違う。

不正グループとは、1件ずつ見ると無関係に見え、共有しているもの(端末、サブネット、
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
    """The home IP address ("subnet.host") of each customer in `who`, as an array.

    `who` の各顧客の自宅の IP アドレス（「サブネット.ホスト」）を配列で返す。
    """
    return (who["home_subnet"] + "." + who["home_host"].astype(str)).to_numpy()


def _pick_merchants(merchants: pd.DataFrame, cfg: GenConfig, rng: np.random.Generator, n: int) -> np.ndarray:
    """Pick `n` different merchants at random, never the two used by the refund scenarios.

    Keeping rings away from those merchants keeps the scenarios apart: a refund spike must not
    look as if a ring caused it.

    加盟店を重複なしでランダムに `n` 個選ぶ。返金のシナリオで使う2つは選ばない。

    不正グループをその加盟店から離しておくと、シナリオが混ざらない。返金の急増が
    不正グループのせいに見えてはいけない。
    """
    usable = merchants.loc[
        ~merchants["merchant_id"].isin([cfg.spike_merchant, cfg.abuse_merchant]), "merchant_id"
    ]
    return rng.choice(usable.to_numpy(), min(n, len(usable)), replace=False)


def _spread(values: np.ndarray, n: int, rng: np.random.Generator) -> np.ndarray:
    """Use every value at least once (when n allows), in random order.

    Example: values [a, b, c] and n = 5 give some order of [a, b, c, a, b].

    値をそれぞれ最低1回は使い(n が足りれば）、順番はランダムにする。

    例: 値が [a, b, c]、n = 5 なら、[a, b, c, a, b] を並べ替えたもの。
    """
    return rng.permutation(np.resize(values, n))


def ring_r1(cfg, rng, fake, merchants, taken):
    """R1, device farm: 8 devices and 3 subnets shared by many cards, at 12 merchants, over three days.

    The link is the device: each card looks normal, but the same few devices keep appearing.
    Out: (the ring's transactions, the customers whose cards are used).

    R1、端末ファーム: 端末8台とサブネット3つを多数のカードが共有する。加盟店 12、3日間。

    つながりは端末。カード1枚ずつは普通に見えるが、同じ少数の端末が何度も現れる。
    出力:（グループの取引、カードを使われた顧客）。
    """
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

    Each stolen card is tried twice for a small amount. The links are the device family (the same
    first 24 characters), one subnet and adjacent card numbers.
    Out: (the ring's transactions, the customers whose cards are used).

    質問例1の題材になるグループ: アラート 340 件、加盟店 18、直近 30 分。

    盗んだカードを1枚につき2回、少額で試す。つながりは、端末の指紋の系列（先頭 24 文字が同じ）、
    1つのサブネット、近いカード番号の3つ。
    出力:（グループの取引、カードを使われた顧客）。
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
    """R3, mule accounts: many unrelated victims send large transfers to the same 3 receiving accounts.

    The link is the receiving account. Most transfers come from a device or IP the victim has
    never used (account takeover), over five days.
    Out: (the ring's transactions, the victims).

    R3、受け子の口座: 関係のない多数の被害者が、同じ3つの受け取り口座に高額を送金する。

    つながりは受け取り口座。送金の多くは、被害者が使ったことのない端末や IP から行われる
    （アカウントの乗っ取り）。5日間。
    出力:（グループの取引、被害者の顧客）。
    """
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
    """R4, merchant collusion: one small merchant, 5 devices, many cards, high amounts, over two days.

    The link is the merchant together with the devices: the merchant itself takes part in the fraud.
    Out: (the ring's transactions, the customers whose cards are used).

    R4、加盟店の共謀: 小さな加盟店1つ、端末5台、多数のカード、高額。2日間。

    つながりは加盟店と端末の組み合わせ。加盟店そのものが不正に加わっている。
    出力:（グループの取引、カードを使われた顧客）。
    """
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
    """R5, low and slow: a few fake accounts spread their transactions thinly over twenty days.

    No shared device and no burst. The only links are one subnet and look-alike phone numbers
    and email addresses, so this ring is the hardest of the five to find.
    Out: (the ring's transactions, the fake accounts).

    R5、少しずつ長く: 少数の偽の口座が、20 日間にわたって取引を薄くばらまく。

    端末の共有も、短時間の集中もない。つながりは1つのサブネットと、よく似た電話番号・
    メールアドレスだけ。5つの中でいちばん見つけにくい。
    出力:（グループの取引、偽の口座の顧客）。
    """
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

    It also sets the ground truth on every ring row: `gt_fraud = 1` and `gt_ring_id`.

    全グループの取引と、それが使う顧客（カード、口座）。

    グループの行すべてに、正解ラベル（`gt_fraud = 1` と `gt_ring_id`）も付ける。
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
