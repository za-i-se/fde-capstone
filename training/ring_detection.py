"""Evaluate ring detection against the planted rings.

    make ingest && make worker           # transactions, alerts and rings must be in the database
    uv run python -m training.ring_detection

The generator's labels say which transactions belong to which planted ring (`gt_ring_id`). They
are read from the label file here and nowhere else in the application. For every planted ring the
detected ring that holds most of its customers is looked up, and the report gives:

    found          a detected ring holds at least half of the ring's customers, and at least half
                   of that detected ring's transactions belong to the planted ring
    coverage       the share of the planted ring's customers (and transactions) in that detected ring
    purity         the share of the detected ring's transactions that belong to the planted ring
    fragments      over how many detected rings the planted ring's customers are spread

and, for the other direction, the detected rings that match no planted ring (false rings) and the
legitimate shared-use transactions (family devices, office networks) that ended up inside a ring.

The command ends with a non-zero status when fewer rings are found than the brief requires (3).

不正グループの検出を、仕込んだグループと突き合わせて評価する。

生成器のラベルには、どの取引がどの仕込んだグループのものかが書いてある（`gt_ring_id`）。
ラベルのファイルを読むのは、アプリ全体でここだけ。仕込んだグループごとに、その顧客をいちばん多く
含む検出されたグループを探し、レポートに次を出す: found（検出されたグループが、そのグループの
顧客の半分以上を含み、かつ、検出されたグループの取引の半分以上が仕込んだグループのもの）、
coverage（網羅率）、purity（純度）、fragments（いくつの検出されたグループに分かれたか）。

逆向きには、どの仕込んだグループにも対応しない検出（誤報）と、グループの中に入ってしまった
正当な共有の取引（家族の端末、オフィスのネットワーク）を出す。

見つけたグループが、課題文の求める数（3）より少なければ、0 以外の終了コードで終わる。
"""

import argparse
import csv
import json
import sys
from collections import Counter, defaultdict
from pathlib import Path

import psycopg

from riskcopilot.config import get_settings
from riskcopilot.db.connection import owner_conninfo

REQUIRED_RINGS = 3


def evaluate(connection: psycopg.Connection, labels: dict[str, dict]) -> dict:
    """Compare the stored rings with the labelled ones. Out: the report as a dict.

    保存されているグループを、ラベルのグループと比べる。出力: レポートの辞書。
    """
    customer_of = dict(connection.execute("SELECT txn_id, customer_ref FROM transactions").fetchall())
    ring_of_customer = dict(connection.execute("SELECT customer_ref, ring_id FROM ring_members").fetchall())
    ring_of_txn = dict(connection.execute("SELECT txn_id, ring_id FROM ring_transactions").fetchall())
    detected = connection.execute(
        "SELECT ring_id, customers, transactions, alerts, merchants, summary->'links' FROM rings "
        "WHERE merged_into IS NULL ORDER BY first_seen"
    ).fetchall()

    planted_txns: dict[str, set[str]] = defaultdict(set)
    decoys = set()
    for txn_id, label in labels.items():
        if txn_id not in customer_of:
            continue
        if label["gt_ring_id"]:
            planted_txns[label["gt_ring_id"]].add(txn_id)
        if label.get("decoy") and label["gt_fraud"] != "1":
            decoys.add(txn_id)
    detected_txns: dict[str, set[str]] = defaultdict(set)
    for txn_id, ring_id in ring_of_txn.items():
        detected_txns[ring_id].add(txn_id)

    planted = {}
    matched = set()
    for name in sorted(planted_txns):
        txns = planted_txns[name]
        customers = {customer_of[t] for t in txns}
        homes = Counter(ring_of_customer[c] for c in customers if c in ring_of_customer)
        best = homes.most_common(1)[0][0] if homes else None
        in_best = detected_txns.get(best, set())
        customer_coverage = homes[best] / len(customers) if best else 0.0
        purity = len(in_best & txns) / len(in_best) if in_best else 0.0
        found = customer_coverage >= 0.5 and purity >= 0.5
        if found:
            matched.add(best)
        planted[name] = {
            "customers": len(customers),
            "transactions": len(txns),
            "detected_ring": best,
            "found": found,
            "customer_coverage": round(customer_coverage, 4),
            "transaction_coverage": round(len(in_best & txns) / len(txns), 4),
            "purity": round(purity, 4),
            "fragments": len(homes),
        }
    found = sum(ring["found"] for ring in planted.values())
    false_rings = [ring_id for ring_id, *_ in detected if ring_id not in matched]
    return {
        "planted_rings": len(planted),
        "rings_found": found,
        "required_by_the_brief": REQUIRED_RINGS,
        "requirement_met": found >= REQUIRED_RINGS,
        "detected_rings": len(detected),
        "false_rings": len(false_rings),
        "false_ring_ids": false_rings,
        "legitimate_shared_use_transactions": {
            "of": len(decoys),
            "inside_a_ring": len(decoys & set(ring_of_txn)),
        },
        "mean_customer_coverage": round(
            sum(r["customer_coverage"] for r in planted.values()) / len(planted), 4
        ),
        "mean_purity": round(sum(r["purity"] for r in planted.values()) / len(planted), 4),
        "planted": planted,
        "detected": [
            {
                "ring_id": ring_id,
                "customers": customers,
                "transactions": transactions,
                "alerts": alerts,
                "merchants": merchants,
                "links": links,
            }
            for ring_id, customers, transactions, alerts, merchants, links in detected
        ],
    }


def main() -> int:
    """Command-line entry point: evaluate the stored rings, write the report, print a summary.

    Returns 1 when fewer rings were found than required, else 0.

    コマンドラインの入口: 保存されているグループを評価し、レポートを書き、要約を表示する。

    見つけたグループが必要な数より少なければ 1、そうでなければ 0 を返す。
    """
    parser = argparse.ArgumentParser(description="Evaluate ring detection against the planted rings.")
    parser.add_argument("--labels", type=Path, default=Path("data/generated/labels/transactions_labels.csv"))
    parser.add_argument("--report-out", type=Path, default=Path("docs/evidence/ring-detection.json"))
    args = parser.parse_args()
    with open(args.labels, encoding="utf-8", newline="") as handle:
        labels = {row["txn_id"]: row for row in csv.DictReader(handle)}
    with psycopg.connect(owner_conninfo(get_settings())) as connection:
        report = evaluate(connection, labels)
    args.report_out.parent.mkdir(parents=True, exist_ok=True)
    args.report_out.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")

    print(
        f"rings found: {report['rings_found']} of {report['planted_rings']} "
        f"(detected {report['detected_rings']}, false {report['false_rings']})"
    )
    for name, ring in report["planted"].items():
        print(
            f"  {name}: found {ring['found']}  customers {ring['customers']}  "
            f"coverage {ring['customer_coverage']}  purity {ring['purity']}  fragments {ring['fragments']}"
        )
    print("legitimate shared use inside a ring:", report["legitimate_shared_use_transactions"])
    if not report["requirement_met"]:
        print(f"FAIL: fewer than {REQUIRED_RINGS} rings found")
        return 1
    print(f"PASS: at least {REQUIRED_RINGS} rings found")
    return 0


if __name__ == "__main__":
    sys.exit(main())
