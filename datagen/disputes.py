"""Chargebacks and disputes, linked to transactions, as two card-network files.

A dispute is a customer's claim against one transaction, sent to the gateway by a card network or
a bank. The gateway has to answer with evidence before a deadline, or it loses the case.
The two networks send the same information in different shapes (a CSV and an XML file with other
field names, other reason codes, local time and amounts in paise), so ingestion has to normalise.
Both files contain clear card numbers and names, exactly as a network would send them.

The reason codes are a small invented set (assumption A-03), not a real network's code table.

チャージバックと異議申し立て。取引にひもづけ、カードネットワーク2社のファイルとして書き出す。

異議とは、1件の取引に対する顧客の申し立てで、カードネットワークや銀行からゲートウェイに届く。
ゲートウェイは期限までに証拠を付けて回答しないと、その件を失う。
2社は同じ情報を違う形で送ってくる（CSV と XML。項目名も理由コードも違い、XML は現地時刻で、
金額はパイサ単位）。そのため、取り込みで同じ形にそろえる必要がある。
どちらのファイルにも、ネットワークが送ってくるとおり、カード番号と氏名が平文で入っている。

理由コードは小さな架空のセット（仮定 A-03）で、実在のネットワークのコード表ではない。
"""

from datetime import timedelta, timezone
from pathlib import Path
from xml.etree import ElementTree as ET

import numpy as np
import pandas as pd

from datagen.config import GenConfig

DAY = 86_400
IST = timezone(timedelta(hours=5, minutes=30))

# What a dispute is about: how often it occurs, how many days the gateway has to answer, and which
# evidence the answer needs. The policies (step 1d) state the same table in prose.
# 異議の種類: 起きる割合、回答までの日数、回答に必要な証拠。
# ポリシー文書（ステップ 1d）にも、同じ表を文章で書く。
CATEGORIES = {
    "fraud_unauthorised": {"share": 0.30, "days": 10, "evidence": ("order_confirmation", "customer_history")},
    "goods_not_received": {"share": 0.25, "days": 14, "evidence": ("order_confirmation", "delivery_proof")},
    "not_as_described": {"share": 0.15, "days": 14, "evidence": ("order_confirmation", "merchant_notes")},
    "credit_not_processed": {"share": 0.12, "days": 10, "evidence": ("order_confirmation", "merchant_notes")},
    "duplicate_processing": {"share": 0.10, "days": 7, "evidence": ("order_confirmation",)},
    "cancelled_subscription": {"share": 0.08, "days": 10, "evidence": ("merchant_notes", "customer_history")},
}  # fmt: skip

# (network, code, category, description). Each network has its own codes for the same categories.
# （ネットワーク、コード、種類、説明）。同じ種類でも、ネットワークごとにコードが違う。
REASON_CODES = [
    ("A", "F10", "fraud_unauthorised", "Fraud: card-absent transaction not authorised by the cardholder"),
    ("A", "F11", "fraud_unauthorised", "Fraud: account takeover"),
    ("A", "C20", "goods_not_received", "Goods or services not received"),
    ("A", "C21", "not_as_described", "Not as described or defective"),
    ("A", "C22", "credit_not_processed", "Credit not processed"),
    ("A", "C23", "cancelled_subscription", "Cancelled recurring transaction"),
    ("A", "P30", "duplicate_processing", "Duplicate processing"),
    ("B", "5101", "fraud_unauthorised", "Unauthorised transaction"),
    ("B", "5102", "fraud_unauthorised", "Unauthorised transaction: account compromised"),
    ("B", "5201", "goods_not_received", "Merchandise not received"),
    ("B", "5202", "not_as_described", "Merchandise not as described"),
    ("B", "5203", "credit_not_processed", "Refund not received"),
    ("B", "5204", "cancelled_subscription", "Subscription cancelled"),
    ("B", "5301", "duplicate_processing", "Transaction processed twice"),
]
# Network B reports a state of its own instead of open / responded / won / lost.
# ネットワーク B は、open / responded / won / lost の代わりに独自の状態名を使う。
XML_STATE = {
    "open": "PENDING_RESPONSE",
    "responded": "REPRESENTED",
    "won": "CLOSED_MERCHANT_FAVOUR",
    "lost": "CLOSED_ISSUER_FAVOUR",
}
INSTRUMENT_COLUMN = {
    "card": "card_number",
    "upi": "upi_id",
    "wallet": "wallet_id",
    "netbanking": "bank_account",
}


def make_disputes(
    txns: pd.DataFrame, canary_refs: set[str], cfg: GenConfig, rng: np.random.Generator
) -> pd.DataFrame:
    """Create the disputes: when each arrives, when it is due, its state, and the transaction it is about.

    The timing is decided first and the transaction second, so the number of open disputes that are
    overdue or due within 48 hours of `demo_now` is exact (sample query 4 needs a known answer).
    Slot 0 is the dispute of sample query 2 (`cfg.showcase_dispute`): goods not received, open,
    a card purchase by a customer with earlier purchases.

    In: all transactions joined with their labels, the canary customers' references, the configuration.
    Out: one row per dispute, sorted by arrival time, with both the file columns and the ground truth
    (`category`, `txn_gt_fraud`, `txn_gt_ring_id`, `due_bucket`, `scenario`).

    異議を作る: いつ届き、いつが期限で、どの状態で、どの取引についてのものか。

    先に時刻を決め、あとから取引を選ぶ。こうすると、`demo_now` の時点で期限を過ぎた open の異議と、
    48 時間以内に期限が来る open の異議の件数がちょうど決まる（質問例4には決まった答えが必要）。
    0番目は質問例2の異議（`cfg.showcase_dispute`）: 商品が届いていない、open、
    それ以前にも購入のある顧客によるカードでの購入。

    入力: 正解ラベルを結合した全取引、機密値を仕込んだ顧客の番号、設定。
    出力: 異議1件につき1行（届いた時刻の順）。ファイルに書く列と、正解ラベル
    （`category`、`txn_gt_fraud`、`txn_gt_ring_id`、`due_bucket`、`scenario`）の両方を持つ。
    """
    n, end = cfg.n_disputes, cfg.hours * 3600
    purchases = txns[txns["txn_kind"] == "purchase"].copy()
    purchases["sec"] = (pd.to_datetime(purchases["timestamp"]) - pd.Timestamp(cfg.start)).dt.total_seconds()
    purchases = purchases.sort_values("sec").reset_index(drop=True)
    sec = purchases["sec"].to_numpy()
    ordinary = (
        (purchases["gt_fraud"] == 0) & (purchases["txn_type"] == "payment") & (purchases["scenario"] == "")
    )
    pools = {
        "fraud": np.flatnonzero(purchases["gt_fraud"] == 1),
        "legit": np.flatnonzero(ordinary),
        "spike": np.flatnonzero(ordinary & (purchases["merchant_id"] == cfg.spike_merchant)),
    }

    # 1. What each dispute is about, and how long the gateway has to answer.
    # 1. それぞれの異議の種類と、回答までの猶予。
    names = list(CATEGORIES)
    category = rng.choice(names, n, p=[CATEGORIES[c]["share"] for c in names]).astype(object)
    category[0] = "goods_not_received"
    window = np.array([CATEGORIES[c]["days"] for c in category]) * DAY

    # 2. Timing. Open disputes are placed around `demo_now`; closed ones anywhere in the month.
    # 2. 時刻。open の異議は `demo_now` の前後に置き、終わった異議は月のどこにでも置く。
    n_open = round(n * cfg.dispute_open_share)
    bucket = np.full(n, "closed", dtype=object)
    bucket[:n_open] = "later"
    bucket[1 : 1 + cfg.n_disputes_overdue] = "overdue"
    bucket[1 + cfg.n_disputes_overdue : 1 + cfg.n_disputes_overdue + cfg.n_disputes_due_48h] = "within_48h"
    due = np.empty(n)
    overdue, soon, later, closed = (bucket == b for b in ("overdue", "within_48h", "later", "closed"))
    due[overdue] = end - rng.uniform(3600, 72 * 3600, overdue.sum())
    due[soon] = end + rng.uniform(60, 48 * 3600 - 60, soon.sum())
    due[later] = end + rng.uniform(48 * 3600 + 60, window[later])
    due[0] = end + 3.25 * DAY  # the showcase dispute still has three days left
    received = due - window
    received[closed] = rng.uniform(3 * DAY, end - DAY, closed.sum())
    due[closed] = received[closed] + window[closed]

    # 3. The disputed transaction: a purchase made 1 to 25 days before the dispute arrived.
    #    Most fraud disputes are about truly fraudulent transactions; the rest are "friendly fraud".
    #    Some of the recent goods-not-received disputes go to the merchant with the operational issue.
    # 3. 対象の取引: 異議が届く 1〜25 日前の購入。
    #    不正の異議の多くは本当に不正な取引についてのもので、残りは「フレンドリー詐欺」
    #    （本人が買ったのに、身に覚えがないと申し立てる）。
    #    最近の「商品が届いていない」の一部は、運用上の問題を抱えた加盟店に向ける。
    used: set[int] = set()
    chosen = np.empty(n, dtype=int)
    chosen[0] = _pick_showcase(purchases, pools["legit"], received[0], canary_refs, cfg, rng)
    used.add(int(chosen[0]))
    for i in range(1, n):
        pool = "legit"
        if category[i] == "fraud_unauthorised" and rng.random() < 0.75:
            pool = "fraud"
        elif category[i] == "goods_not_received" and received[i] > end - 14 * DAY and rng.random() < 0.2:
            pool = "spike"
        position = _pick(pools[pool], sec, received[i], rng, used)
        if position is None:
            position = _pick(pools["legit"], sec, received[i], rng, used)
        if position is None:
            raise ValueError("no transaction is old enough to be disputed; n_disputes is too large")
        chosen[i] = position
        used.add(position)

    # 4. A few disputes are about canary customers, so the network files contain their card numbers.
    # 4. 一部の異議は機密値を仕込んだ顧客のものにする。ネットワークのファイルにそのカード番号が入る。
    is_canary = purchases["customer_ref"].isin(canary_refs) & (purchases["payment_method"] == "card")
    scenario = np.full(n, "", dtype=object)
    scenario[0] = "showcase"
    slots = iter(np.flatnonzero(closed & (category != "fraud_unauthorised")))
    for position in rng.permutation(np.flatnonzero(is_canary))[: cfg.n_canary_disputes]:
        slot = next((s for s in slots if sec[position] + 3600 < received[s]), None)
        if slot is None:
            break
        if int(position) not in used:
            chosen[slot], scenario[slot] = position, "canary"
            used.add(int(position))

    # 5. State. A dispute about real fraud is usually lost; a legitimate purchase is usually won.
    #    Some lost disputes were never answered: the deadline passed with no response.
    # 5. 状態。本当の不正についての異議はたいてい負け、正当な購入についての異議はたいてい勝つ。
    #    負けた異議の一部は、回答しないまま期限が過ぎたもの。
    txn = purchases.iloc[chosen].reset_index(drop=True)
    true_fraud = txn["gt_fraud"].to_numpy() == 1
    draw = rng.random(n)
    status = np.where(draw < np.where(true_fraud, 0.15, 0.35), "responded", "won")
    status = np.where(draw >= np.where(true_fraud, 0.25, 0.80), "lost", status).astype(object)
    status[~closed] = "open"
    responded = np.minimum(received + rng.uniform(0.2, 0.95, n) * window, end - 60)
    never_answered = (status == "lost") & (due < end) & (rng.random(n) < 0.3)
    responded[(status == "open") | never_answered] = np.nan

    # 6. Identifiers, network and the network's own reason code.
    # 6. ID、ネットワーク、そのネットワークの理由コード。
    showcase_number = int(cfg.showcase_dispute.split("-")[1])
    numbers = rng.choice(np.setdiff1d(np.arange(10_000, 100_000), [showcase_number]), n - 1, replace=False)
    network = np.full(n, "A", dtype=object)
    network[rng.choice(np.arange(1, n), cfg.n_disputes_xml, replace=False)] = "B"
    codes = pd.DataFrame(REASON_CODES, columns=["network", "code", "category", "description"])
    reason = [
        codes[(codes["network"] == net) & (codes["category"] == cat)].sample(1, random_state=rng).iloc[0]
        for net, cat in zip(network, category, strict=True)
    ]
    partial = (rng.random(n) < 0.12) & (scenario != "showcase")
    amount = np.where(partial, txn["amount"] * rng.uniform(0.3, 0.9, n), txn["amount"]).round(2)
    start = pd.Timestamp(cfg.start)
    disputes = pd.DataFrame(
        {
            "dispute_id": [cfg.showcase_dispute, *(f"CB-{number}" for number in numbers)],
            "network": network,
            "txn_id": txn["txn_id"],
            "reason_code": [r["code"] for r in reason],
            "reason_description": [r["description"] for r in reason],
            "amount": amount,
            "currency": txn["currency"],
            "payment_method": txn["payment_method"],
            "instrument": [row[INSTRUMENT_COLUMN[row["payment_method"]]] for row in txn.to_dict("records")],
            "account_holder": txn["customer_name"],
            "merchant_id": txn["merchant_id"],
            "received_at": start + pd.to_timedelta(received.round(), unit="s"),
            "due_at": start + pd.to_timedelta(due.round(), unit="s"),
            "status": status,
            "responded_at": start + pd.to_timedelta(responded.round(), unit="s"),
            "category": category,
            "txn_gt_fraud": txn["gt_fraud"],
            "txn_gt_ring_id": txn["gt_ring_id"],
            "due_bucket": bucket,
            "scenario": scenario,
        }
    )
    return disputes.sort_values(["received_at", "dispute_id"]).reset_index(drop=True)


def _pick(
    pool: np.ndarray, sec: np.ndarray, received: float, rng: np.random.Generator, used: set[int]
) -> int | None:
    """Pick an unused transaction from `pool` that happened 1 to 25 days before `received`.

    In: positions of the candidate transactions (in time order), every transaction's time, the time
    the dispute arrives, and the positions already taken. Out: one position, or None if none fits.

    `pool` の中から、`received` の 1〜25 日前に起きた、まだ使っていない取引を1つ選ぶ。

    入力: 候補の取引の位置（時刻順）、全取引の時刻、異議が届く時刻、使用済みの位置。
    出力: 位置を1つ。合うものがなければ None。
    """
    times = sec[pool]
    low, high = np.searchsorted(times, [received - 25 * DAY, received - DAY])
    if high <= low:
        low, high = 0, np.searchsorted(times, received - 3600)
    for _ in range(30):
        if high <= low:
            return None
        position = int(pool[rng.integers(low, high)])
        if position not in used:
            return position
    return next((int(p) for p in pool[low:high] if int(p) not in used), None)


def _pick_showcase(
    purchases: pd.DataFrame,
    pool: np.ndarray,
    received: float,
    canary_refs: set[str],
    cfg: GenConfig,
    rng: np.random.Generator,
) -> int:
    """Pick the transaction behind the showcase dispute (sample query 2).

    It has to make a good demonstration: a card purchase of a moderate amount, 3 to 12 days before
    the dispute, at an ordinary merchant, by an ordinary customer who bought at least three times
    before (so "customer history" exists as evidence). If nothing fits, the wishes are dropped one
    by one, which only happens with the small test configuration.

    見本の異議（質問例2）の対象になる取引を選ぶ。

    デモとして成り立つ取引にする: 中くらいの金額のカードでの購入で、異議の 3〜12 日前、
    普通の加盟店で、それ以前に3回以上購入している普通の顧客によるもの
    （証拠の「顧客の履歴」が存在するように）。合うものがなければ条件を1つずつ外す。
    そうなるのは、テスト用の小さい設定のときだけ。
    """
    candidates = purchases.iloc[pool]
    earlier_purchases = purchases.groupby("customer_ref").cumcount().iloc[pool]
    wishes = [
        candidates["sec"].between(received - 12 * DAY, received - 3 * DAY),
        candidates["payment_method"] == "card",
        ~candidates["customer_ref"].isin(canary_refs) & (candidates["decoy"] == ""),
        ~candidates["merchant_id"].isin([cfg.spike_merchant, cfg.abuse_merchant]),
        candidates["amount"].between(2_000, 60_000),
        earlier_purchases >= 3,
    ]
    for n_wishes in range(len(wishes), 0, -1):
        fits = np.logical_and.reduce([wish.to_numpy() for wish in wishes[:n_wishes]])
        if fits.any():
            return int(rng.choice(pool[fits]))
    raise ValueError("no transaction can carry the showcase dispute")


def _utc(times: pd.Series) -> pd.Series:
    """Format times as UTC text ("2026-11-20T08:33:11Z"); a missing time becomes an empty string.

    時刻を UTC の文字列（"2026-11-20T08:33:11Z"）にする。時刻がなければ空文字。
    """
    return times.dt.strftime("%Y-%m-%dT%H:%M:%SZ").fillna("")


def write_network_a_csv(
    disputes: pd.DataFrame, path: Path, n_duplicates: int, rng: np.random.Generator
) -> int:
    """Write network A's file: a CSV in UTC, with amounts in rupees.

    The network re-sends a few cases, so some rows appear twice at the end of the file. Ingestion has
    to be idempotent: a repeated row must not create a second dispute.
    Out: the number of rows written (disputes + duplicates).

    ネットワーク A のファイルを書く: CSV、時刻は UTC、金額はルピー。

    ネットワークは一部の案件を再送するので、ファイルの末尾に同じ行がもう一度現れる。
    取り込みは冪等でなければならない: 同じ行が2回来ても、異議を2件作ってはいけない。
    出力: 書いた行数（異議 + 重複）。
    """
    a = disputes[disputes["network"] == "A"]
    rows = pd.DataFrame(
        {
            "dispute_id": a["dispute_id"],
            "txn_id": a["txn_id"],
            "reason_code": a["reason_code"],
            "reason_description": a["reason_description"],
            "dispute_amount": a["amount"],
            "currency": a["currency"],
            "payment_method": a["payment_method"],
            "account_number": a["instrument"],
            "account_holder_name": a["account_holder"],
            "merchant_id": a["merchant_id"],
            "received_at": _utc(a["received_at"]),
            "due_at": _utc(a["due_at"]),
            "status": a["status"],
            "responded_at": _utc(a["responded_at"]),
        }
    )
    resent = rows.iloc[np.sort(rng.choice(len(rows), n_duplicates, replace=False))]
    rows = pd.concat([rows, resent])
    rows.to_csv(path, index=False)
    return len(rows)


def write_network_b_xml(disputes: pd.DataFrame, path: Path, cfg: GenConfig) -> int:
    """Write network B's file: XML with its own field names, India time (+05:30) and amounts in paise.

    Out: the number of disputes written.

    ネットワーク B のファイルを書く: XML。項目名は独自、時刻はインド時間（+05:30）、金額はパイサ単位。

    出力: 書いた異議の件数。
    """
    b = disputes[disputes["network"] == "B"]
    root = ET.Element(
        "ChargebackFile",
        network="CardNet B",
        generated=cfg.demo_now.astimezone(IST).isoformat(timespec="seconds"),
        count=str(len(b)),
    )
    for d in b.to_dict("records"):
        case = ET.SubElement(root, "Chargeback")
        ET.SubElement(case, "CaseId").text = d["dispute_id"]
        ET.SubElement(case, "AcquirerReference").text = d["txn_id"]
        ET.SubElement(case, "Reason", code=d["reason_code"]).text = d["reason_description"]
        ET.SubElement(case, "Amount", currency=d["currency"], minorUnits=str(round(d["amount"] * 100)))
        ET.SubElement(case, "Instrument", type=d["payment_method"]).text = d["instrument"]
        ET.SubElement(case, "AccountHolder").text = d["account_holder"]
        ET.SubElement(case, "MerchantId").text = d["merchant_id"]
        ET.SubElement(case, "Received").text = d["received_at"].astimezone(IST).isoformat(timespec="seconds")
        ET.SubElement(case, "RespondBy").text = d["due_at"].astimezone(IST).isoformat(timespec="seconds")
        ET.SubElement(case, "State").text = XML_STATE[d["status"]]
        if pd.notna(d["responded_at"]):
            responded_at = d["responded_at"].astimezone(IST).isoformat(timespec="seconds")
            ET.SubElement(case, "RespondedAt").text = responded_at
    tree = ET.ElementTree(root)
    ET.indent(tree)
    tree.write(path, encoding="utf-8", xml_declaration=True)
    return len(b)


def reason_code_table() -> pd.DataFrame:
    """The reference table of reason codes: network, code, category, description, days to answer, evidence.

    The application may read this table (a gateway knows the networks' rulebooks); it holds no labels.

    理由コードの参照表: ネットワーク、コード、種類、説明、回答までの日数、必要な証拠。

    アプリが読んでよい表（ゲートウェイはネットワークの規則集を知っている）。正解ラベルは含まない。
    """
    table = pd.DataFrame(REASON_CODES, columns=["network", "reason_code", "category", "description"])
    table["response_days"] = table["category"].map(lambda c: CATEGORIES[c]["days"])
    table["required_evidence"] = table["category"].map(lambda c: ";".join(CATEGORIES[c]["evidence"]))
    return table


def dispute_labels(disputes: pd.DataFrame) -> pd.DataFrame:
    """The ground truth of the disputes, for evaluation only (written to labels/).

    Out: one row per dispute: its true category, whether the disputed transaction is fraud and in
    which ring, where its deadline lies relative to `demo_now`, and the evidence its category requires.

    異議の正解ラベル。評価だけに使う（labels/ に書く）。

    出力: 異議1件につき1行。本当の種類、対象の取引が不正かどうかとどのグループか、
    期限が `demo_now` から見てどこにあるか、その種類が必要とする証拠。
    """
    labels = disputes[
        ["dispute_id", "network", "category", "txn_gt_fraud", "txn_gt_ring_id", "due_bucket", "scenario"]
    ]
    labels = labels.rename(columns={"category": "gt_category"})
    return labels.assign(
        required_evidence=labels["gt_category"].map(lambda c: ";".join(CATEGORIES[c]["evidence"]))
    )
