"""Evaluate the refund analysis against the planted merchant scenarios.

    make ingest && make worker           # transactions, rings and complaints must be in the database
    uv run python -m training.merchant_monitoring

The generator planted two merchants and wrote down what is wrong with each
(labels/merchant_scenarios.json): one whose refund rate jumped because of a delivery problem (the
brief's M-20431, sample question 3), and one where a few customers claim refunds again and again.
Every other merchant is ordinary.

The script runs the application's own analysis on every merchant and compares:

    found      each planted merchant gets the cause that was planted
    quiet      no ordinary merchant gets a cause

The command fails if a planted merchant is missed or named wrongly, or an ordinary one is flagged.

返金の分析を、仕込んだ加盟店のシナリオと突き合わせて評価する。

生成器は、加盟店を2つ仕込み、それぞれ何が起きているかを記録している（labels/merchant_scenarios.json）:
配送の問題で返金率が跳ね上がった加盟店（課題文の M-20431。サンプル質問 3）と、少数の顧客が繰り返し返金を
受けている加盟店。ほかの加盟店は、すべて普通。

このスクリプトは、すべての加盟店にアプリ自身の分析を当て、仕込んだ加盟店が仕込んだとおりの原因になるか、
普通の加盟店に原因が付かないかを比べる。見逃し、取り違え、誤った指摘があれば、コマンドは失敗で終わる。
"""

import argparse
import json
import sys
from pathlib import Path

import psycopg

from riskcopilot.config import get_settings
from riskcopilot.db.connection import app_conninfo
from riskcopilot.disputes.deadlines import now_for
from riskcopilot.monitoring.merchants import NO_FINDING, refund_analysis


def main() -> int:
    """Command-line entry point: analyse every merchant, compare, write the report. Returns 1 on a miss.

    コマンドラインの入口: すべての加盟店を分析し、比べ、レポートを書く。外れがあれば 1 を返す。
    """
    parser = argparse.ArgumentParser(description="Evaluate merchant refund monitoring against the labels.")
    parser.add_argument("--labels", type=Path, default=Path("data/generated/labels/merchant_scenarios.json"))
    parser.add_argument("--report-out", type=Path, default=Path("docs/evidence/merchant-monitoring.json"))
    args = parser.parse_args()
    planted = {
        merchant_id: scenario["scenario"]
        for merchant_id, scenario in json.loads(args.labels.read_text(encoding="utf-8")).items()
    }
    settings = get_settings()
    now = now_for(settings)
    with psycopg.connect(app_conninfo(settings)) as connection:
        merchants = [row[0] for row in connection.execute("SELECT merchant_id FROM merchants ORDER BY 1")]
        analyses = {merchant_id: refund_analysis(connection, merchant_id, now) for merchant_id in merchants}
    flagged = {m: a.cause for m, a in analyses.items() if a.cause != NO_FINDING}
    found = {m: flagged.get(m, NO_FINDING) == expected for m, expected in planted.items()}
    wrongly_flagged = sorted(set(flagged) - set(planted))
    passed = all(found.values()) and not wrongly_flagged
    report = {
        "as_of": now.isoformat(),
        "merchants": len(merchants),
        "planted": planted,
        "planted_found_with_the_right_cause": sum(found.values()),
        "ordinary_merchants": len(merchants) - len(planted),
        "ordinary_merchants_flagged": len(wrongly_flagged),
        "wrongly_flagged": wrongly_flagged,
        "analyses_of_the_planted_merchants": {m: analyses[m].as_dict() for m in planted if m in analyses},
        "passed": passed,
    }
    args.report_out.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    for merchant_id, expected in planted.items():
        got = flagged.get(merchant_id, NO_FINDING)
        print(f"{merchant_id}: planted {expected}, found {got} {'ok' if got == expected else 'WRONG'}")
    print(f"ordinary merchants flagged: {len(wrongly_flagged)} of {len(merchants) - len(planted)}")
    print("PASS" if passed else "FAIL")
    return 0 if passed else 1


if __name__ == "__main__":
    sys.exit(main())
