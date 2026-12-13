"""Build the dataset.

    uv run python -m datagen.build --paysim data/raw/paysim/PS_20174392719_1491204439457_log.csv
    uv run python -m datagen.build --synthetic-base --small        # tests and CI

Output (default: data/generated/, git-ignored because it contains clear sensitive values):

    transactions.csv            raw batch transactions (card numbers, CVVs, names ... in clear)
    transactions_stream.jsonl   the last transactions by time, as streaming JSON in a different shape
    reference/merchants.csv     merchant profiles
    labels/                     ground truth for evaluation only; the application never ingests it
    canaries.json               known sensitive values that the leakage tests search for
    manifest.json               configuration, row counts and file hashes (same seed, same hashes)

and, linked to the transactions: chargebacks_network_a.csv and chargebacks_network_b.xml (disputes),
device_gateway_logs.jsonl (logs), complaints/complaints_text.jsonl and complaints/eml/ (complaints),
evidence/ (merchant evidence as PDFs and scanned images, with uploads.csv) and policies/ (PDFs).

データセットを組み立てる（実行のしかたは上のコマンド）。

出力先は既定で data/generated/。機密の値が平文で入るので git 対象外。

    transactions.csv            生のバッチ取引（カード番号、CVV、氏名などが平文）
    transactions_stream.jsonl   時刻が最後のほうの取引。CSV と違う形の streaming JSON
    reference/merchants.csv     加盟店のプロフィール
    labels/                     評価専用の正解ラベル。アプリは取り込まない
    canaries.json               漏えいテストが検索する、既知の機密値
    manifest.json               設定、件数、ファイルのハッシュ（同じ seed なら同じハッシュ）

取引にひもづくものとして、chargebacks_network_a.csv と chargebacks_network_b.xml（異議）、
device_gateway_logs.jsonl（ログ）、complaints/complaints_text.jsonl と complaints/eml/（苦情）、
evidence/（加盟店の証拠。PDF とスキャン画像、uploads.csv つき）、policies/（PDF）も書く。
"""

import argparse
import hashlib
import json
from dataclasses import asdict
from pathlib import Path

import numpy as np
import pandas as pd
from faker import Faker

from datagen.complaints import (
    load_complaint_sources,
    make_complaints,
    synthetic_complaint_sources,
    write_complaints,
)
from datagen.config import GenConfig
from datagen.disputes import (
    dispute_labels,
    make_disputes,
    reason_code_table,
    write_network_a_csv,
    write_network_b_xml,
)
from datagen.entities import apply_decoys, build_beneficiaries, build_customers, build_merchants
from datagen.evidence import evidence_file_labels, make_evidence, write_evidence
from datagen.logs import load_system_logs, make_log_events, synthetic_system_logs
from datagen.paysim import load_paysim, synthetic_base
from datagen.policies import make_policies, write_policies
from datagen.rings import PATTERNS, make_rings
from datagen.transactions import enrich_base, make_refund_abuse, make_refunds

RAW_COLUMNS = [
    "txn_id", "timestamp", "amount", "currency", "payment_method", "txn_type", "txn_kind", "refund_of",
    "card_number", "card_expiry", "card_cvv", "upi_id", "wallet_id", "bank_account", "ifsc",
    "customer_ref", "customer_name", "customer_email", "customer_phone",
    "merchant_id", "device_fingerprint", "ip_address", "beneficiary_account",
]  # fmt: skip
LABEL_COLUMNS = ["txn_id", "gt_fraud", "gt_ring_id", "decoy", "scenario"]
# Which customer fields count as sensitive values a leak test can search for by exact match.
# CVV and expiry are left out: three or four digits appear by chance everywhere.
# 顧客のどの項目を、漏えいテストが完全一致で検索できる機密値として扱うか。
# CVV と有効期限は除く。3〜4桁の数字は偶然どこにでも現れるため。
CANARY_FIELDS = {
    "name": "name", "email": "email", "phone": "phone", "address": "address", "pan": "pan",
    "upi_id": "upi_id", "bank_account": "bank_account", "wallet_id": "wallet_id",
    "device_fingerprint": "device_a", "ip_address": "home_ip",
}  # fmt: skip


def generate(
    cfg: GenConfig,
    base: pd.DataFrame,
    system_logs: dict[str, list[str]] | None = None,
    complaint_sources: list[dict] | None = None,
) -> dict:
    """Pure function: configuration and base rows in, data frames out. Nothing is written here.

    In: the configuration, the base rows (PaySim, or the stand-in), the system log lines (Loghub)
    and the source complaints (CFPB). A stand-in is made for the last two when none are given.
    Out: a dict: `batch` and `stream` (raw transactions), `labels`, `merchants`, `canary_customers`,
    `disputes`, `log_events`, `log_labels`, `log_secrets`, `complaints`, `complaint_labels`,
    `complaint_secrets`, `evidence` (rendered documents), `dispute_evidence` and `policies`.

    Each source after the transactions draws from a random stream of its own. Adding or changing
    one source therefore never changes the files of another.

    純粋な関数: 設定と元データを受け取り、表を返す。ここではファイルを書かない。

    入力: 設定、土台の行（PaySim または代用データ）、システムログの行（Loghub）、
    元になる苦情（CFPB）。あとの2つは、渡さなければ代用データを作る。
    出力: 辞書。`batch` と `stream`（生の取引）、`labels`、`merchants`、`canary_customers`、
    `disputes`、`log_events`、`log_labels`、`log_secrets`、`complaints`、`complaint_labels`、
    `complaint_secrets`、`evidence`（描画ずみの文書）、`dispute_evidence`、`policies`。

    取引よりあとのソースは、それぞれ専用の乱数の列を使う。
    そのため、あるソースを足したり変えたりしても、ほかのソースのファイルは変わらない。
    """
    rng = np.random.default_rng(cfg.seed)
    fake = Faker("en_IN")
    fake.seed_instance(cfg.seed)
    taken: set[str] = set()

    customers = build_customers(rng, fake, cfg.n_customers, taken, n_canary=cfg.n_canary_customers)
    merchants = build_merchants(rng, fake, cfg.n_merchants, (cfg.spike_merchant, cfg.abuse_merchant))
    beneficiaries = build_beneficiaries(rng, cfg.n_beneficiaries)
    apply_decoys(customers, rng, cfg.decoy_nat_customers, cfg.decoy_shared_device_pairs)

    # How many rows of each kind, so that the total is exactly n_transactions.
    # 種類ごとの行数を決める。合計がちょうど n_transactions になるようにする。
    # The brief says to keep the fraud cases, so all of them stay
    # 課題文が「不正の事例は残す」と言っているので、全件を残す
    fraud = base[base["isFraud"] == 1]
    n_refunds = int(cfg.n_transactions * cfg.refund_share)
    n_abuse = 2 * cfg.abuse_customers * cfg.abuse_refunds_per_customer
    n_legit = cfg.n_transactions - len(fraud) - n_refunds - n_abuse - sum(cfg.ring_sizes.values())
    if n_legit <= 0:
        raise ValueError("n_transactions is too small for the fraud rows, refunds and rings")
    legit = base[base["isFraud"] == 0].sample(n=n_legit, random_state=cfg.seed)

    txns = enrich_base(pd.concat([fraud, legit]), customers, merchants, beneficiaries, cfg, rng)
    refunds = make_refunds(txns, cfg, rng, n_refunds)
    refunds["uid"] = len(txns) + np.arange(n_refunds)
    abuse = make_refund_abuse(customers, merchants, cfg, rng, uid_start=len(txns) + n_refunds)
    rings, ring_customers = make_rings(cfg, rng, fake, merchants, beneficiaries, taken)
    rings["uid"] = len(txns) + n_refunds + n_abuse + np.arange(len(rings))
    customers = pd.concat([customers, ring_customers], ignore_index=True)
    customers["home_ip"] = customers["home_subnet"] + "." + customers["home_host"].astype(str)

    # Sort by time, and only now hand out transaction IDs: an ID says nothing about where a row came from.
    # 時刻順に並べてから、はじめて取引 ID を振る。ID からは行の由来が分からない。
    rows = pd.concat([txns, refunds, abuse, rings], ignore_index=True)
    rows = rows.sort_values(["sec", "uid"]).reset_index(drop=True)
    rows["txn_id"] = [f"T-{i:07d}" for i in range(1, len(rows) + 1)]
    rows["refund_of"] = rows["parent_uid"].map(rows.set_index("uid")["txn_id"]).fillna("")
    rows["timestamp"] = (pd.Timestamp(cfg.start) + pd.to_timedelta(rows["sec"], unit="s")).dt.strftime(
        "%Y-%m-%dT%H:%M:%SZ"
    )
    is_stream = rows.index >= len(rows) - cfg.n_stream

    _place_canaries(rows, customers, is_stream, rng)

    # Attach the customer's details and the one instrument that matches the payment method.
    # 顧客の情報と、決済手段に合う支払い手段1つだけを付ける。
    rows = rows.merge(customers, on="customer_ref", how="left", validate="many_to_one")
    method = rows["method"]
    raw = pd.DataFrame(
        {
            "txn_id": rows["txn_id"],
            "timestamp": rows["timestamp"],
            "amount": rows["amount"].round(2),
            "currency": "INR",
            "payment_method": method,
            "txn_type": rows["txn_type"],
            "txn_kind": rows["kind"],
            "refund_of": rows["refund_of"],
            "card_number": rows["pan"].where(method == "card", ""),
            "card_expiry": rows["card_expiry"].where(method == "card", ""),
            "card_cvv": rows["cvv"].where(method == "card", ""),
            "upi_id": rows["upi_id"].where(method == "upi", ""),
            "wallet_id": rows["wallet_id"].where(method == "wallet", ""),
            "bank_account": rows["bank_account"].where(method == "netbanking", ""),
            "ifsc": rows["ifsc"].where(method == "netbanking", ""),
            "customer_ref": rows["customer_ref"],
            "customer_name": rows["name"],
            "customer_email": rows["email"],
            "customer_phone": rows["phone"],
            "merchant_id": rows["merchant_id"],
            "device_fingerprint": rows["device"],
            "ip_address": rows["ip"],
            "beneficiary_account": rows["beneficiary"],
        }
    )[RAW_COLUMNS]
    labels = rows[["txn_id", "gt_fraud", "gt_ring_id", "decoy", "scenario"]][LABEL_COLUMNS]
    canary_customers = customers[customers["is_canary"]]

    # Sources linked to the transactions. They see the labels (to plant scenarios), the app does not.
    # 取引にひもづくソース。シナリオを仕込むために正解ラベルを見るが、アプリは見ない。
    with_labels = raw.merge(labels, on="txn_id", validate="one_to_one")
    disputes = make_disputes(
        with_labels, set(canary_customers["customer_ref"]), cfg, np.random.default_rng([cfg.seed, 2])
    )
    log_rng = np.random.default_rng([cfg.seed, 3])
    if system_logs is None:
        system_logs = synthetic_system_logs(cfg.n_system_log_lines // 3, log_rng)
    log_events, log_labels, log_secrets = make_log_events(with_labels, customers, system_logs, cfg, log_rng)
    complaint_rng = np.random.default_rng([cfg.seed, 5])
    if complaint_sources is None:
        complaint_sources = synthetic_complaint_sources(cfg.n_complaints, complaint_rng)
    complaints, complaint_labels, complaint_secrets = make_complaints(
        complaint_sources, with_labels, disputes, customers, merchants, cfg, complaint_rng
    )
    evidence, dispute_evidence = make_evidence(
        disputes, with_labels, customers, merchants, cfg, np.random.default_rng([cfg.seed, 6])
    )
    return {
        "batch": raw[~is_stream].reset_index(drop=True),
        "stream": raw[is_stream].reset_index(drop=True),
        "labels": labels,
        "merchants": merchants.drop(columns="weight"),
        "canary_customers": canary_customers,
        "disputes": disputes,
        "log_events": log_events,
        "log_labels": log_labels,
        "log_secrets": log_secrets,
        "complaints": complaints,
        "complaint_labels": complaint_labels,
        "complaint_secrets": complaint_secrets,
        "evidence": evidence,
        "dispute_evidence": dispute_evidence,
        "policies": make_policies(),
    }


def _place_canaries(rows: pd.DataFrame, customers: pd.DataFrame, is_stream: np.ndarray, rng) -> None:
    """Make sure every canary customer pays by card in the batch file and by UPI in the stream.

    It overwrites, in place, the customer, device and IP of randomly chosen ordinary purchases.
    Fraud rows, refunds and scenario rows are never used, so the labels stay true.

    機密値を仕込んだ顧客が全員、バッチではカード、ストリームでは UPI で支払うようにする。

    ランダムに選んだ通常の購入の顧客・端末・IP を、その場で書き換える。
    不正の行、返金、シナリオの行は使わないので、正解ラベルは変わらない。
    """
    refunded = set(rows.loc[rows["parent_uid"] >= 0, "parent_uid"])
    plain = (
        (rows["kind"] == "purchase")
        & (rows["gt_fraud"] == 0)
        & (rows["scenario"] == "")
        & ~rows["uid"].isin(refunded)
    )
    canaries = customers[customers["is_canary"]]
    for part, method in ((~is_stream, "card"), (is_stream, "upi")):
        slots = rng.choice(
            rows.index[plain & part & (rows["method"] == method)], len(canaries), replace=False
        )
        rows.loc[slots, "customer_ref"] = canaries["customer_ref"].to_numpy()
        rows.loc[slots, "device"] = canaries["device_a"].to_numpy()
        rows.loc[slots, "ip"] = canaries["home_ip"].to_numpy()


def stream_event(row: dict) -> dict:
    """The streaming shape differs from the CSV on purpose: ingestion must normalise both.

    In: one row of the raw table as a dict. Out: the nested JSON event for the stream file.

    ストリームの形はわざと CSV と変えてある。取り込みで両方を同じ形にそろえる必要がある。

    入力: 生の表の1行（辞書）。出力: ストリームのファイルに書く、入れ子の JSON イベント。
    """
    instrument = {
        "card": {
            "card": {"number": row["card_number"], "expiry": row["card_expiry"], "cvv": row["card_cvv"]}
        },
        "upi": {"upi_id": row["upi_id"]},
        "wallet": {"wallet_id": row["wallet_id"]},
        "netbanking": {"bank": {"account": row["bank_account"], "ifsc": row["ifsc"]}},
    }[row["payment_method"]]
    return {
        "event_id": row["txn_id"],
        "occurred_at": row["timestamp"],
        "amount": {"value": row["amount"], "currency": row["currency"]},
        "type": row["txn_type"],
        "kind": row["txn_kind"],
        "refund_of": row["refund_of"] or None,
        "payment": {
            "method": row["payment_method"],
            **instrument,
            "beneficiary": row["beneficiary_account"] or None,
        },
        "customer": {
            "ref": row["customer_ref"],
            "name": row["customer_name"],
            "email": row["customer_email"],
            "phone": row["customer_phone"],
        },
        "merchant_id": row["merchant_id"],
        "device": {"fingerprint": row["device_fingerprint"], "ip": row["ip_address"]},
    }


def write(data: dict, cfg: GenConfig, out: Path, base_name: str) -> dict:
    """Write every file, then the canary list and a manifest with counts and hashes.

    In: the frames from `generate`, the configuration, the output folder and the name of the base.
    Out: the manifest (also written to manifest.json).

    全ファイルを書き、そのあと機密値の一覧と、件数・ハッシュ入りの manifest を書く。

    入力: `generate` が返した表、設定、出力先のフォルダ、土台のデータの名前。
    出力: manifest（manifest.json にも書く）。
    """
    (out / "labels").mkdir(parents=True, exist_ok=True)
    (out / "reference").mkdir(exist_ok=True)
    data["batch"].to_csv(out / "transactions.csv", index=False)
    with open(out / "transactions_stream.jsonl", "w", encoding="utf-8") as f:
        for row in data["stream"].to_dict(orient="records"):
            f.write(json.dumps(stream_event(row), ensure_ascii=False) + "\n")
    data["merchants"].to_csv(out / "reference" / "merchants.csv", index=False)

    labels = data["labels"]
    labels.to_csv(out / "labels" / "transactions_labels.csv", index=False)
    everything = pd.concat([data["batch"], data["stream"]]).merge(labels, on="txn_id")
    rings = [
        {
            "ring_id": ring_id,
            "pattern": PATTERNS[ring_id],
            "transactions": len(members),
            "merchants": int(members["merchant_id"].nunique()),
            "first_timestamp": members["timestamp"].min(),
            "last_timestamp": members["timestamp"].max(),
        }
        for ring_id, members in everything[everything["gt_ring_id"] != ""].groupby("gt_ring_id")
    ]
    _write_json(out / "labels" / "rings.json", rings)
    _write_json(
        out / "labels" / "merchant_scenarios.json",
        {
            cfg.spike_merchant: {
                "scenario": "operational_issue",
                "note": "refunds from many unrelated customers on their own devices; not fraud, not abuse",
                **refund_rates(everything[everything["merchant_id"] == cfg.spike_merchant], cfg),
            },
            cfg.abuse_merchant: {
                "scenario": "refund_abuse",
                "note": f"{cfg.abuse_customers} customers buy and claim a refund again and again",
                "abuse_refunds": int((everything["scenario"] == "refund_abuse").sum() // 2),
            },
        },
    )

    # Disputes: one file per card network, the reason code table, and the labels.
    # 異議: カードネットワークごとのファイル、理由コードの表、正解ラベル。
    disputes = data["disputes"]
    n_csv_rows = write_network_a_csv(
        disputes,
        out / "chargebacks_network_a.csv",
        cfg.n_dispute_duplicate_rows,
        np.random.default_rng([cfg.seed, 4]),
    )
    write_network_b_xml(disputes, out / "chargebacks_network_b.xml", cfg)
    reason_code_table().to_csv(out / "reference" / "reason_codes.csv", index=False)
    dispute_labels(disputes).to_csv(out / "labels" / "disputes_labels.csv", index=False)

    # Device and gateway logs, and the labels of their events.
    # 端末とゲートウェイのログと、そのイベントの正解ラベル。
    with open(out / "device_gateway_logs.jsonl", "w", encoding="utf-8") as f:
        for event in data["log_events"]:
            f.write(json.dumps(event, ensure_ascii=False) + "\n")
    data["log_labels"].to_csv(out / "labels" / "log_events_labels.csv", index=False)

    # Complaints: one JSON-lines file for the text ones, one .eml file per email, and the labels.
    # 苦情: テキストのものは JSON lines のファイル1つ、メールは1通ごとに .eml ファイル。それと正解ラベル。
    complaint_text = write_complaints(data["complaints"], out / "complaints")
    complaint_labels = data["complaint_labels"]
    complaint_labels.to_csv(out / "labels" / "complaints_labels.csv", index=False)

    # Merchant evidence: the files, the list of uploads, and three label files. `evidence_text.jsonl`
    # holds the words printed in each file: the ground truth for text extraction and OCR.
    # 加盟店の証拠: ファイル、アップロードの一覧、正解ラベル3つ。`evidence_text.jsonl` には
    # 各ファイルに印刷した言葉が入る。テキスト抽出と OCR の正解になる。
    evidence = data["evidence"]
    evidence_text = write_evidence(evidence, out / "evidence")
    file_labels = evidence_file_labels(evidence)
    file_labels.to_csv(out / "labels" / "evidence_files.csv", index=False)
    data["dispute_evidence"].to_csv(out / "labels" / "dispute_evidence.csv", index=False)
    with open(out / "labels" / "evidence_text.jsonl", "w", encoding="utf-8") as f:
        for document in evidence:
            f.write(json.dumps({"file_name": document["file_name"], "text": document["text"]}) + "\n")
    write_policies(data["policies"], out / "policies")

    # Canaries: record each value together with the files it really appears in.
    # (For emails and evidence this is a group of files: the search runs over the text a reader
    # sees, because a mail file encodes its lines and a scanned image holds no text at all.)
    # 機密値: 値ごとに、実際にその値が現れるファイルを記録する。
    # （メールと証拠はファイルのまとまりで記録する。検索は、読む人に見える文章に対して行う。
    # メールのファイルは行を符号化していて、スキャン画像には文字のデータがそもそもないため。）
    files = [
        "transactions.csv",
        "transactions_stream.jsonl",
        "chargebacks_network_a.csv",
        "chargebacks_network_b.xml",
        "device_gateway_logs.jsonl",
    ]
    text = {name: (out / name).read_text(encoding="utf-8") for name in files} | complaint_text | evidence_text
    files += [*complaint_text, *evidence_text]
    known_values = [
        {"type": kind, "value": str(customer[column]), "customer_ref": customer["customer_ref"]}
        for customer in data["canary_customers"].to_dict(orient="records")
        for kind, column in CANARY_FIELDS.items()
    ] + [{**secret, "customer_ref": ""} for secret in data["log_secrets"] + data["complaint_secrets"]]
    canaries = [
        {**known, "planted_in": [name for name in files if known["value"] in text[name]]}
        for known in known_values
    ]
    _write_json(out / "canaries.json", canaries)

    manifest = {
        "base": base_name,
        "config": {**asdict(cfg), "start": cfg.start.isoformat(), "demo_now": cfg.demo_now.isoformat()},
        "counts": {
            "transactions": len(everything),
            "transactions_batch_csv": len(data["batch"]),
            "transactions_stream_jsonl": len(data["stream"]),
            "fraud": int(everything["gt_fraud"].sum()),
            "fraud_share": round(float(everything["gt_fraud"].mean()), 4),
            "refunds": int((everything["txn_kind"] == "refund").sum()),
            "customers": int(everything["customer_ref"].nunique()),
            "merchants": len(data["merchants"]),
            "rings": {r["ring_id"]: r["transactions"] for r in rings},
            "canary_values": len(canaries),
            "disputes": len(disputes),
            "disputes_network_a_csv_rows": n_csv_rows,
            "disputes_network_b_xml": int((disputes["network"] == "B").sum()),
            "disputes_by_status": disputes["status"].value_counts().sort_index().to_dict(),
            "disputes_open_overdue": int((disputes["due_bucket"] == "overdue").sum()),
            "disputes_open_due_within_48h": int((disputes["due_bucket"] == "within_48h").sum()),
            "log_lines": len(data["log_events"]),
            "log_lines_by_source": pd.Series([e["source"] for e in data["log_events"]])
            .value_counts()
            .sort_index()
            .to_dict(),
            "planted_log_secrets": len(data["log_secrets"]),
            "complaints": len(complaint_labels),
            "complaints_by_format": complaint_labels["format"].value_counts().sort_index().to_dict(),
            "complaints_by_link": complaint_labels["link_kind"]
            .replace("", "none")
            .value_counts()
            .sort_index()
            .to_dict(),
            "complaints_by_planted": complaint_labels["planted"]
            .replace("", "none")
            .value_counts()
            .sort_index()
            .to_dict(),
            "evidence_files": len(file_labels),
            "evidence_by_type": file_labels["doc_type"].value_counts().sort_index().to_dict(),
            "evidence_by_format": file_labels["format"].value_counts().sort_index().to_dict(),
            "evidence_prompt_injections": int((file_labels["planted"] == "prompt_injection").sum()),
            "evidence_full_card_numbers": int(file_labels["full_pan"].sum()),
            "disputes_with_evidence": int((data["dispute_evidence"]["available_evidence"] != "").sum()),
            "disputes_with_complete_evidence": int(
                (
                    (data["dispute_evidence"]["available_evidence"] != "")
                    & data["dispute_evidence"]["complete"]
                ).sum()
            ),
            "policies": len(data["policies"]),
        },
        "contains_clear_sensitive_data": [
            *files,
            "canaries.json",
            "reference/merchants.csv",
            "labels/evidence_text.jsonl",
        ],
        "sha256": {
            str(p.relative_to(out)): hashlib.sha256(p.read_bytes()).hexdigest()
            for p in sorted(out.rglob("*"))
            if p.is_file() and p.name != "manifest.json"
        },
    }
    _write_json(out / "manifest.json", manifest)
    return manifest


def refund_rates(merchant_rows: pd.DataFrame, cfg: GenConfig) -> dict:
    """Measured refund rate (refunds / purchases) of one merchant, before and during the last days.

    Out: `before` and `last_days` (purchases, refunds, rate), and the `ratio` of the two rates.

    1つの加盟店の返金率（返金 ÷ 購入）の実測値。最後の数日とそれ以前に分けて出す。

    出力: `before` と `last_days`（購入数、返金数、率）と、2つの率の比 `ratio`。
    """
    spike_start = (cfg.demo_now - pd.Timedelta(days=cfg.spike_days)).strftime("%Y-%m-%dT%H:%M:%SZ")
    in_spike = merchant_rows["timestamp"] >= spike_start
    rates = {}
    for name, rows in (("before", merchant_rows[~in_spike]), ("last_days", merchant_rows[in_spike])):
        purchases = int(((rows["txn_kind"] == "purchase") & (rows["txn_type"] == "payment")).sum())
        refunds = int((rows["txn_kind"] == "refund").sum())
        rates[name] = {
            "purchases": purchases,
            "refunds": refunds,
            "rate": round(refunds / max(purchases, 1), 4),
        }
    rates["ratio"] = round(rates["last_days"]["rate"] / max(rates["before"]["rate"], 1e-9), 2)
    return rates


def _write_json(path: Path, content) -> None:
    """Write `content` to `path` as readable JSON (indented, non-ASCII text kept as it is).

    `content` を読みやすい JSON（字下げつき、日本語などはそのまま）で `path` に書く。
    """
    path.write_text(json.dumps(content, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")


def main() -> None:
    """Command-line entry point: read the options, load the base data, generate and write the dataset.

    It prints the row counts at the end, so a run shows at a glance what was produced.

    コマンドラインの入口: オプションを読み、土台のデータを読み込み、データセットを生成して書き出す。

    最後に件数を表示するので、何ができたかが実行結果からひと目で分かる。
    """
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    source = parser.add_mutually_exclusive_group(required=True)
    source.add_argument("--paysim", type=Path, help="path to the PaySim CSV from Kaggle")
    source.add_argument("--synthetic-base", action="store_true", help="use a PaySim-shaped stand-in")
    parser.add_argument("--loghub", type=Path, help="folder with the Loghub sample files (system logs)")
    parser.add_argument("--cfpb", type=Path, help="CFPB complaints sample written by datagen.cfpb")
    parser.add_argument("--small", action="store_true", help="small configuration for tests and CI")
    parser.add_argument("--out", type=Path, default=Path("data/generated"))
    args = parser.parse_args()

    cfg = GenConfig.small() if args.small else GenConfig()
    if args.paysim:
        base, base_name = load_paysim(args.paysim), f"paysim:{args.paysim.name}"
    else:
        base, base_name = synthetic_base(cfg.n_transactions * 2, cfg.seed), "synthetic-base"
    system_logs = None
    if args.loghub:
        system_logs = load_system_logs(args.loghub, cfg.n_system_log_lines // 3)
        base_name += " + loghub"
    complaint_sources = None
    if args.cfpb:
        complaint_sources = load_complaint_sources(args.cfpb)
        base_name += " + cfpb"
    manifest = write(generate(cfg, base, system_logs, complaint_sources), cfg, args.out, base_name)
    print(json.dumps(manifest["counts"], indent=2))


if __name__ == "__main__":
    main()
