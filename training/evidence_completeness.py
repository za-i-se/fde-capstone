"""Evaluate evidence assembly against the labels: does the copilot know what each dispute has and lacks?

    make ingest                          # disputes, reference data and evidence must be in the database
    uv run python -m training.evidence_completeness

The generator recorded, for every dispute, which evidence its category requires, which documents
were really produced and which are missing (labels/dispute_evidence.csv). Some packs lack a
required document on purpose. The script assembles the evidence of every dispute with the
application's own code and compares:

    required, on file, missing    the three lists, as sets
    complete                      whether nothing required is missing

"Evidence completeness" (the measure the brief names) is the share of disputes for which all four
agree with the label. It is reported for all disputes and for those that have any evidence, where
a mistake is possible in both directions. The target is 90% (NFR-20); below it the command fails.

証拠集めを、ラベルと突き合わせて評価する: コパイロットは、各異議に何があり、何が欠けているかを
正しく把握しているか。

生成器は、異議ごとに、その種類が求める証拠、実際に作られた文書、欠けている文書を記録している
（labels/dispute_evidence.csv）。一部は、わざと必要な文書を欠かしてある。このスクリプトは、
すべての異議の証拠をアプリ自身のコードで集め、required・on file・missing の3つの一覧と、
complete（必要なものが何も欠けていないか）を比べる。

「証拠がそろう割合」（課題文が挙げている指標）は、この4つがすべてラベルと一致した異議の割合。
すべての異議と、証拠が1つでもある異議（どちらの向きにも間違えうる）について報告する。
目標は 90%（NFR-20）。下回ったら、コマンドは失敗で終わる。
"""

import argparse
import csv
import json
import sys
from pathlib import Path

import psycopg

from riskcopilot.config import get_settings
from riskcopilot.db.connection import owner_conninfo
from riskcopilot.disputes.evidence import assemble

TARGET = 0.90


def as_set(text: str) -> set[str]:
    """A ";"-separated label field as a set. Example: "a;b" -> {"a", "b"}; "" -> set().

    ";" で区切ったラベルの項目を、集合にする。例: "a;b" → {"a", "b"}、"" → 空の集合。
    """
    return {part for part in text.split(";") if part}


def evaluate(connection: psycopg.Connection, labels: list[dict]) -> dict:
    """Assemble every labelled dispute and compare with its label. Out: the report as a dict.

    ラベルのある異議をすべて集め、ラベルと比べる。出力: レポートの辞書。
    """
    rows = {"all": [0, 0], "with_evidence": [0, 0], "labelled_incomplete_with_evidence": [0, 0]}
    wrong = []
    for label in labels:
        pack = assemble(connection, label["dispute_id"])
        truth = {
            "required": as_set(label["required_evidence"]),
            "on_file": as_set(label["available_evidence"]),
            "missing": as_set(label["missing_evidence"]),
            "complete": label["complete"] == "True",
        }
        got = {
            "required": set(pack.required),
            "on_file": set(pack.on_file),
            "missing": set(pack.missing),
            "complete": pack.sufficient,
        }
        agrees = got == truth
        groups = ["all"]
        if truth["on_file"]:
            groups.append("with_evidence")
            if not truth["complete"]:
                groups.append("labelled_incomplete_with_evidence")
        for group in groups:
            rows[group][0] += 1
            rows[group][1] += agrees
        if not agrees and len(wrong) < 20:
            wrong.append(label["dispute_id"])
    report = {
        name: {"disputes": total, "agree": agree, "share": round(agree / total, 4) if total else None}
        for name, (total, agree) in rows.items()
    }
    share = report["with_evidence"]["share"] or 0.0
    return report | {"target": TARGET, "target_met": share >= TARGET, "examples_that_differ": wrong}


def main() -> int:
    """Command-line entry point: evaluate, write the report, print it. Returns 1 below the target.

    コマンドラインの入口: 評価し、レポートを書き、表示する。目標を下回ったら 1 を返す。
    """
    parser = argparse.ArgumentParser(description="Evaluate evidence assembly against the labels.")
    parser.add_argument("--labels", type=Path, default=Path("data/generated/labels/dispute_evidence.csv"))
    parser.add_argument("--report-out", type=Path, default=Path("docs/evidence/evidence-completeness.json"))
    args = parser.parse_args()
    with open(args.labels, encoding="utf-8", newline="") as handle:
        labels = list(csv.DictReader(handle))
    with psycopg.connect(owner_conninfo(get_settings())) as connection:
        report = evaluate(connection, labels)
    args.report_out.parent.mkdir(parents=True, exist_ok=True)
    args.report_out.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(report, indent=2))
    if not report["target_met"]:
        print(f"FAIL: below the target of {TARGET}")
        return 1
    print(f"PASS: evidence completeness {report['with_evidence']['share']} >= {TARGET}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
