"""Close the oldest open cases as simulated analysts, so that the dashboards have outcomes to count.

    uv run python -m training.simulated_outcomes --target 1500
    uv run python -m training.simulated_outcomes --report-out docs/evidence/simulated-outcomes.json

In production an analyst closes a case as fraud or as a false alarm, and the false positive rate
is counted from those outcomes. This project has no analysts working its synthetic cases, so this
script stands in for them. It is a simulation and is marked as one everywhere:

- The cases are closed by users named `u-sim-analyst-N` ("Simulated analyst N"), never by a demo
  user a person logs in as. Anything counted from outcomes can therefore say how much of it is simulated.
- The decision comes from the ground truth of the synthetic data (labels/transactions_labels.csv):
  a case is `fraud` if one of its alerted transactions is fraud there, otherwise `false_alarm`.
  A simulated analyst is always right, which a person is not.
- The application still never reads the labels. Only this script does, and it lives with the
  evaluation scripts, outside the application.

It goes through the same door as a person: the analyst takes the case, then closes it with the
database's function, and both steps are in the audit log. Cases somebody already took are left
alone. Running it again closes only what is missing to reach the target.

開いているケースを、古いものから、模擬のアナリストとして閉じる。ダッシュボードが数える outcome を作るため。

本番では、アナリストがケースを fraud か false alarm として閉じ、false positive rate は、その outcome から
数える。このプロジェクトには、合成データのケースを担当するアナリストがいない。このスクリプトが、その代わりを
する。これは模擬であり、どこから見ても模擬だと分かるようにしてある:

- 閉じるのは `u-sim-analyst-N`（"Simulated analyst N"）という利用者。人がログインする見本の利用者では
  閉じない。だから、outcome から数えたものは、そのうちどれだけが模擬かを言える。
- 判断は、合成データの正解（labels/transactions_labels.csv）から決める: アラートが出た取引のどれかが
  正解で不正なら `fraud`、そうでなければ `false_alarm`。模擬のアナリストは、必ず正しい。人は、そうではない。
- アプリは、いまも正解ラベルを読まない。読むのはこのスクリプトだけで、評価用のスクリプトと同じ場所
  （アプリの外）に置いてある。

通る入口は、人と同じ: アナリストがケースを担当し、データベースの関数で閉じる。どちらも監査ログに残る。
すでに誰かが担当しているケースには、手を出さない。もう一度動かすと、目標に足りない分だけを閉じる。
"""

import argparse
import csv
import json
import logging
import random
from datetime import datetime, timedelta
from pathlib import Path

import psycopg

from riskcopilot.access import audit, notes
from riskcopilot.access.control import Access
from riskcopilot.access.roles import ANALYST
from riskcopilot.config import get_settings
from riskcopilot.db.connection import app_conninfo
from riskcopilot.disputes.deadlines import now_for
from riskcopilot.log_safety import install_log_redaction

logger = logging.getLogger("riskcopilot.training")

SIMULATION = "simulation"
SIMULATED_PREFIX = "u-sim-analyst-"
SIMULATED_ANALYSTS = tuple((f"{SIMULATED_PREFIX}{n}", f"Simulated analyst {n}") for n in (1, 2, 3))
# Hours from a case's last alert until it is closed: at least two, about a day on average, at most ten days.
# ケースの最後のアラートから、閉じるまでの時間: 最短 2 時間、平均は約 1 日、最長 10 日。
SHORTEST_HOURS, TYPICAL_HOURS, LONGEST_HOURS = 2.0, 22.0, 240.0


def fraud_transactions(labels: Path) -> dict[str, bool]:
    """Read the ground truth: transaction ID to whether it is fraud.

    正解を読む: 取引の ID から、不正かどうかへ。
    """
    with open(labels, encoding="utf-8", newline="") as handle:
        return {row["txn_id"]: row["gt_fraud"] == "1" for row in csv.DictReader(handle)}


def ensure_analysts(connection: psycopg.Connection) -> int:
    """Create the simulated analysts with the analyst role, if they are missing. Out: how many were created.

    The audit log shows them as made by "simulation", not by an administrator.

    模擬のアナリストを、アナリストの役割と一緒に作る（いなければ）。出力: 作った人数。

    監査ログには、管理者ではなく "simulation" が作ったこととして残る。
    """
    created = 0
    for user_id, name in SIMULATED_ANALYSTS:
        inserted = connection.execute(
            "INSERT INTO users (user_id, display_name) VALUES (%s, %s) "
            "ON CONFLICT DO NOTHING RETURNING user_id",
            (user_id, name),
        ).fetchone()
        if inserted is None:
            continue
        connection.execute(
            "INSERT INTO user_roles (user_id, role, granted_by) VALUES (%s, %s, %s)",
            (user_id, ANALYST, SIMULATION),
        )
        audit.append(
            connection, SIMULATION, "role_granted", resource=f"user:{user_id}", detail={"role": ANALYST}
        )
        created += 1
    return created


def simulate(
    connection: psycopg.Connection,
    access: Access,
    truth: dict[str, bool],
    target: int,
    now: datetime,
    seed: int = 7,
) -> dict:
    """Close open cases, oldest first, until `target` cases are closed by simulated analysts.

    In: the application role's connection, the ground truth, how many cases the simulation should
    have closed in all, and the application's clock (no case is closed later than that).
    Out: {"target", "closed_before", "closed_now", "fraud", "false_alarm", "skipped_without_label",
    "alerts_closed", "alerts_in_false_alarms", "false_positive_rate"}; the last three are counted
    over everything the simulation has closed, this run and earlier ones.
    Each case is committed on its own, so a run that stops half-way leaves whole cases behind.

    開いているケースを古いものから閉じ、模擬のアナリストが閉じたケースを `target` 件にする。

    入力: アプリ用の役割の接続、正解、模擬が閉じているべき件数の合計、アプリの時計（それより後の時刻では
    閉じない）。出力: 上の辞書。最後の3つは、今回とこれまでに模擬が閉じたものすべてから数える。
    ケースは1件ずつ確定する。途中で止まっても、中途半端なケースは残らない。
    """
    ensure_analysts(connection)
    connection.commit()
    like = SIMULATED_PREFIX + "%"
    before = connection.execute(
        "SELECT count(*) FROM cases WHERE status = 'closed' AND closed_by LIKE %s", (like,)
    ).fetchone()[0]
    candidates = connection.execute(
        "SELECT c.case_id, c.last_alert_at, array_agg(a.txn_id) FROM cases c JOIN alerts a USING (case_id) "
        "WHERE c.status = 'open' AND c.assigned_to IS NULL AND c.last_alert_at < %s "
        "GROUP BY c.case_id ORDER BY c.opened_at, c.case_id",
        (now,),
    ).fetchall()
    connection.rollback()
    chance = random.Random(seed)  # noqa: S311 - a repeatable spread of closing times, not a secret
    counts = {"fraud": 0, "false_alarm": 0, "skipped_without_label": 0}
    closed = 0
    for case_id, last_alert_at, transactions in candidates:
        if before + closed >= target:
            break
        if any(txn_id not in truth for txn_id in transactions):
            counts["skipped_without_label"] += 1
            continue
        outcome = "fraud" if any(truth[txn_id] for txn_id in transactions) else "false_alarm"
        hours = min(LONGEST_HOURS, SHORTEST_HOURS + chance.expovariate(1 / (TYPICAL_HOURS - SHORTEST_HOURS)))
        analyst = SIMULATED_ANALYSTS[closed % len(SIMULATED_ANALYSTS)][0]
        notes.assign_case(connection, access, analyst, case_id)
        notes.close_case(
            connection, access, analyst, case_id, outcome, min(now, last_alert_at + timedelta(hours=hours))
        )
        connection.commit()
        counts[outcome] += 1
        closed += 1
    alerts, in_false_alarms = connection.execute(
        "SELECT coalesce(sum(alerts), 0), coalesce(sum(alerts) FILTER (WHERE outcome = 'false_alarm'), 0) "
        "FROM cases WHERE status = 'closed' AND closed_by LIKE %s",
        (like,),
    ).fetchone()
    connection.rollback()
    return {
        "target": target,
        "closed_before": before,
        "closed_now": closed,
        **counts,
        "alerts_closed": int(alerts),
        "alerts_in_false_alarms": int(in_false_alarms),
        "false_positive_rate": round(in_false_alarms / alerts, 4) if alerts else None,
    }


def main() -> int:
    """Command-line entry point: close cases up to the target and print the counts.

    コマンドラインの入口: 目標の件数までケースを閉じ、件数を表示する。
    """
    parser = argparse.ArgumentParser(description="Close the oldest open cases as simulated analysts.")
    parser.add_argument(
        "--target", type=int, default=1500, help="cases the simulation should have closed in all"
    )
    parser.add_argument("--labels", type=Path, default=Path("data/generated/labels/transactions_labels.csv"))
    parser.add_argument("--report-out", type=Path, help="write the counts to this JSON file")
    args = parser.parse_args()
    install_log_redaction()
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    settings = get_settings()
    conninfo = app_conninfo(settings)
    with psycopg.connect(conninfo) as connection:
        report = simulate(
            connection, Access(conninfo), fraud_transactions(args.labels), args.target, now_for(settings)
        )
    report = {
        "what": "Cases closed by simulated analysts, deciding from the ground truth of the synthetic data. "
        "Not decisions of people.",
        **report,
    }
    for key, value in report.items():
        logger.info("%s: %s", key, value)
    if args.report_out:
        args.report_out.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
