"""Turn PaySim rows into payment-gateway transactions, and add refunds.

Rows are built as "proto" rows first (time as seconds from the start, a temporary `uid`).
`build.py` sorts them by time and only then gives them their final `txn_id`, so an ID never
reveals whether a row came from PaySim, a refund or a ring.

PaySim の行を決済ゲートウェイの取引に変え、返金を足す。

行はまず「仮の行」として作る（時刻は開始からの秒数、ID は仮の `uid`）。
`build.py` が時刻順に並べてから最終的な `txn_id` を振るので、ID から
その行が PaySim、返金、不正グループのどれに由来するかは分からない。
"""

import numpy as np
import pandas as pd

from datagen.config import GenConfig
from datagen.entities import new_device, random_ip

# PaySim knows five transaction types. The gateway needs a payment method for each.
# PaySim の取引の種類は5つ。ゲートウェイでは、それぞれに決済手段が必要になる。
METHOD_BY_TYPE = {
    "PAYMENT": (("card", "upi", "wallet"), (0.50, 0.35, 0.15)),
    "TRANSFER": (("upi", "netbanking"), (0.60, 0.40)),
    "CASH_OUT": (("wallet", "card", "upi"), (0.50, 0.30, 0.20)),
    "CASH_IN": (("wallet", "upi"), (0.60, 0.40)),
    "DEBIT": (("card", "netbanking"), (0.70, 0.30)),
}
PROTO_COLUMNS = [
    "uid", "sec", "amount", "txn_type", "method", "customer_ref", "merchant_id", "device", "ip",
    "beneficiary", "kind", "parent_uid", "gt_fraud", "gt_ring_id", "scenario",
]  # fmt: skip


def proto_frame(n: int, **columns) -> pd.DataFrame:
    """A frame of proto rows with defaults for the columns a caller does not set.

    In: the number of rows, and any columns as keyword arguments. Out: a frame with PROTO_COLUMNS.

    仮の行の表を作る。呼び出し側が指定しなかった列には既定値を入れる。

    入力: 行数と、キーワード引数で渡す列。出力: PROTO_COLUMNS の列を持つ表。
    """
    defaults = {
        "uid": -1, "beneficiary": "", "kind": "purchase", "parent_uid": -1,
        "gt_fraud": 0, "gt_ring_id": "", "scenario": "", "txn_type": "payment",
    }  # fmt: skip
    frame = pd.DataFrame({**defaults, **columns}, index=range(n))
    return frame[PROTO_COLUMNS]


def enrich_base(
    base: pd.DataFrame,
    customers: pd.DataFrame,
    merchants: pd.DataFrame,
    beneficiaries: np.ndarray,
    cfg: GenConfig,
    rng: np.random.Generator,
) -> pd.DataFrame:
    """Give every sampled PaySim row a customer, merchant, payment method, device and IP.

    Out: proto rows, one per base row (fraud rows keep `gt_fraud = 1`).

    抽出した PaySim の各行に、顧客、加盟店、決済手段、端末、IP を付ける。

    出力: 土台の行1つにつき1行の、仮の行（不正の行は `gt_fraud = 1` のまま）。
    """
    base = base.reset_index(drop=True)
    n = len(base)
    is_fraud = base["isFraud"].to_numpy().astype(bool)
    types = base["type"].to_numpy()
    # Time. PaySim's volume per day is very uneven (two days have under 1,000 legitimate rows and the
    # last day has none), while a gateway's daily volume is steady. So a legitimate row keeps PaySim's
    # hour of the day and gets a day drawn evenly over the period. Fraud rows keep PaySim's own time.
    # 時刻。PaySim は日ごとの件数が極端に偏っている（正常な行が 1,000 件未満の日が2日あり、
    # 最終日は 0 件）。ゲートウェイの1日の件数は安定しているので、正常な行は PaySim の
    # 「何時台か」だけを使い、日は期間内で均等に引く。不正の行は PaySim の時刻のまま。
    hour_of_day = (base["step"].to_numpy() - 1) % 24
    sec = rng.integers(0, cfg.hours // 24, n) * 86400 + hour_of_day * 3600 + rng.integers(0, 3600, n)

    # Some customers transact far more than others.
    # 取引の多い顧客と少ない顧客がいる。
    activity = rng.lognormal(0, 1, len(customers))
    activity /= activity.sum()
    cust = rng.choice(len(customers), n, p=activity)

    # PaySim fraud comes in bursts (a TRANSFER, then a CASH_OUT of the same amount in the same hour).
    # Keep that structure: one victim per burst, the rows minutes apart.
    # PaySim の不正はまとまって起きる（TRANSFER のあと、同じ時間帯に同じ金額の CASH_OUT）。
    # その構造を残す: まとまり1つにつき被害者は1人、行どうしは数分の差。
    if is_fraud.any():
        fraud = base[is_fraud]
        burst = fraud.groupby(["step", "amount"]).ngroup().to_numpy()
        n_bursts = burst.max() + 1
        cust[is_fraud] = rng.choice(len(customers), n_bursts, p=activity)[burst]
        burst_start = (fraud["step"].to_numpy() - 1) * 3600 + rng.integers(0, 3300, n_bursts)[burst]
        sec[is_fraud] = burst_start + rng.integers(0, 300, len(fraud))

    method = np.empty(n, dtype=object)
    for paysim_type, (names, shares) in METHOD_BY_TYPE.items():
        rows = types == paysim_type
        method[rows] = rng.choice(names, rows.sum(), p=shares)

    # Device and IP: usually the customer's own. The planted signal is how often they are not.
    # 端末と IP: ふつうは顧客自身のもの。そうでない割合が、仕込んだ手がかりになる。
    c = customers.iloc[cust]
    device = np.where(rng.random(n) < 0.7, c["device_a"].to_numpy(), c["device_b"].to_numpy()).astype(object)
    unseen_device = rng.random(n) < np.where(is_fraud, cfg.p_new_device_fraud, cfg.p_new_device_legit)
    device[unseen_device] = [new_device(rng) for _ in range(unseen_device.sum())]
    ip = (c["home_subnet"] + "." + c["home_host"].astype(str)).to_numpy().astype(object)
    foreign_ip = rng.random(n) < np.where(is_fraud, cfg.p_foreign_ip_fraud, cfg.p_foreign_ip_legit)
    ip[foreign_ip] = [random_ip(rng) for _ in range(foreign_ip.sum())]

    beneficiary = np.full(n, "", dtype=object)
    sends_money = np.isin(types, ["TRANSFER", "CASH_OUT"])
    beneficiary[sends_money] = rng.choice(beneficiaries, sends_money.sum())

    return proto_frame(
        n,
        uid=np.arange(n),
        sec=sec,
        amount=base["amount"].to_numpy(),
        txn_type=np.char.lower(types.astype(str)),
        method=method,
        customer_ref=c["customer_ref"].to_numpy(),
        merchant_id=rng.choice(merchants["merchant_id"].to_numpy(), n, p=merchants["weight"].to_numpy()),
        device=device,
        ip=ip,
        beneficiary=beneficiary,
        gt_fraud=is_fraud.astype(int),
    )


def make_refunds(
    txns: pd.DataFrame, cfg: GenConfig, rng: np.random.Generator, n_refunds: int
) -> pd.DataFrame:
    """Refund rows for ordinary purchases. One merchant's refund rate triples in the last week.

    The spike is an operational problem (many unrelated customers, their own devices), not fraud.

    In: the purchases, and how many refunds to make.
    Out: refund rows whose `parent_uid` points to the purchase being refunded.

    通常の購入に対する返金の行。1つの加盟店だけ、最後の1週間に返金率が約3倍になる。

    この急増は運用上の問題（関係のない多数の顧客が、自分の端末から）で、不正ではない。

    入力: 購入の行と、作る返金の件数。
    出力: 返金の行。`parent_uid` が、返金される購入を指す。
    """
    end = cfg.hours * 3600
    eligible = txns[(txns["txn_type"] == "payment") & (txns["gt_fraud"] == 0)]
    in_spike = (eligible["merchant_id"] == cfg.spike_merchant) & (
        eligible["sec"] >= end - cfg.spike_days * 86400
    )
    chance = np.where(in_spike, cfg.spike_factor, 1.0)
    picked = rng.choice(len(eligible), n_refunds, replace=False, p=chance / chance.sum())
    original = eligible.iloc[picked]

    refunds = original.copy()
    # Refunded within 48 hours, and always before the end of the data.
    # 返金は 48 時間以内、かつ必ずデータの期間内に起きる。
    longest_wait = np.minimum(48 * 3600, end - 1 - original["sec"].to_numpy())
    refunds["sec"] = original["sec"].to_numpy() + (rng.uniform(0.05, 1.0, n_refunds) * longest_wait).astype(
        int
    )
    partial = rng.random(n_refunds) < 0.3
    refunds["amount"] = np.where(
        partial, original["amount"] * rng.uniform(0.2, 0.9, n_refunds), original["amount"]
    )
    refunds["amount"] = refunds["amount"].round(2)
    refunds["kind"] = "refund"
    refunds["parent_uid"] = original["uid"].to_numpy()
    refunds["scenario"] = np.where(in_spike.to_numpy()[picked], "refund_spike", "")
    return refunds.reset_index(drop=True)


def make_refund_abuse(
    customers: pd.DataFrame, merchants: pd.DataFrame, cfg: GenConfig, rng: np.random.Generator, uid_start: int
) -> pd.DataFrame:
    """A few customers who buy from one merchant and claim a refund again and again (abuse, not fraud).

    Out: the purchases followed by their refunds, all marked `scenario = "refund_abuse"`.

    1つの加盟店で買っては返金を繰り返す少数の顧客（不正ではなく、返金の乱用）。

    出力: 購入の行と、その返金の行。どれも `scenario = "refund_abuse"` の目印つき。
    """
    ordinary = customers.index[~customers["is_canary"] & (customers["decoy"] == "")].to_numpy()
    abusers = customers.loc[rng.choice(ordinary, cfg.abuse_customers, replace=False)]
    n = cfg.abuse_customers * cfg.abuse_refunds_per_customer
    who = abusers.iloc[np.repeat(np.arange(cfg.abuse_customers), cfg.abuse_refunds_per_customer)]
    bought_at = rng.integers(0, cfg.hours * 3600 - 3 * 3600, n)
    amount = np.round(rng.uniform(3_000, 15_000, n), 2)
    shared = {
        "amount": amount,
        "method": "card",
        "customer_ref": who["customer_ref"].to_numpy(),
        "merchant_id": cfg.abuse_merchant,
        "device": who["device_a"].to_numpy(),
        "ip": (who["home_subnet"] + "." + who["home_host"].astype(str)).to_numpy(),
        "scenario": "refund_abuse",
    }
    purchases = proto_frame(n, uid=uid_start + np.arange(n), sec=bought_at, **shared)
    refunds = proto_frame(
        n,
        uid=uid_start + n + np.arange(n),
        sec=bought_at + rng.integers(20 * 60, 120 * 60, n),
        kind="refund",
        parent_uid=purchases["uid"].to_numpy(),
        **shared,
    )
    return pd.concat([purchases, refunds], ignore_index=True)
