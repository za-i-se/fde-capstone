"""The risk numbers for the people who do the work, as the console's Overview shows them.

Alert volume, false positive rate, the backlog of cases and its age, dispute win rate, deadlines
at risk and the health of the release that scores now. They are counted from the views of the
schema `metrics` (migration 0019), the same ones the Grafana dashboard reads, so a number has
one definition wherever it is shown. What depends on "now" is counted at the application's clock.

Who may see them follows the permissions people have already: whoever reads cases sees the
numbers about alerts and cases, and whoever also reads disputes sees the dispute numbers. There
is no permission of its own for this screen. Nothing here names a record or a person: the views
hold counts, times and categories only.

仕事をする人のための、リスクの数字。コンソールの Overview が見せる形で返す。

alert の件数、false positive rate、ケースの滞留と経過日数、dispute の勝率、危ない期限、いま採点している
リリースの健康。schema `metrics` の view（migration 0019）から数える。Grafana のダッシュボードが読むのと
同じ view なので、数字の定義は、どこに出しても1つ。「いま」に頼るものは、アプリの時計で数える。

誰が見られるかは、すでにある権限に従う: ケースを読める人は、alert とケースの数字を見られる。dispute も
読める人は、dispute の数字も見られる。この画面だけの権限は、作らない。
ここには、記録や人を名指しするものはない: view が持つのは、件数・時刻・区分だけ。
"""

from datetime import datetime, timedelta

import psycopg

from riskcopilot.access.control import Access
from riskcopilot.access.roles import READ_CASES, READ_DISPUTES
from riskcopilot.disputes.deadlines import work_queue
from riskcopilot.monitoring import drift, releases

# The periods the overview can look back over, in days. / Overview がさかのぼれる期間（日数）。
PERIODS = (7, 30, 90)
AGES = (
    ("under 1 day", 1),
    ("1 to 3 days", 3),
    ("3 to 7 days", 7),
    ("7 to 14 days", 14),
    ("over 14 days", None),
)
# The code that only names the type of transaction says nothing about why an alert was raised.
# 取引の種類を言うだけのコードは、alert が出た理由を何も言わない。
NOT_A_REASON = "M_TRANSACTION_TYPE"
TOP_REASONS = 8


def share(part: int, whole: int) -> float | None:
    """A share between 0 and 1 with four decimals, or None of nothing. Example: (654, 4381) -> 0.1493.

    0〜1 の割合（小数4桁）。分母が 0 なら None。
    """
    return round(part / whole, 4) if whole else None


def risk_overview(
    connection: psycopg.Connection, access: Access, user_id: str, now: datetime, days: int = 30
) -> dict:
    """The risk numbers over the last `days` days up to `now`, for a person who may see them.

    Out: {"as_of", "days", "alerts": {"total", "high", "review", "by_day", "by_reason"},
    "false_positives": {"closed_alerts", "fraud_alerts", "false_alarms", "rate"},
    "cases": {"open", "unassigned", "median_age_days", "by_age", "closed": {"fraud", "false_alarm"},
    "median_hours_to_close"},
    "disputes": {"won", "lost", "win_rate", "overdue", "due_soon", "later"}, "release": {...},
    "model": the drift check (riskcopilot.monitoring.drift.check)}.
    Alerts, closed cases and decided disputes are those of the period; open cases and deadlines
    are as they stand at `now`. `disputes` is None for a person who does not read disputes.
    `false_positives` counts alerts, and an alert is raised for one transaction: `closed_alerts`
    are the alerts of the cases closed in the period, `fraud_alerts` and `false_alarms` those of
    the cases closed as fraud and as a false alarm (they add up to `closed_alerts`), `rate` the
    share of false alarms. The outcome is given to a case, so every alert of a case counts with
    the outcome of its case (ADR 0031). `cases.closed` counts the cases themselves.
    Raises `ValueError` for a period that is not offered.

    直近 `days` 日（`now` まで）のリスクの数字を、見てよい人に返す。

    出力: 上の辞書。alert、閉じたケース、決着した dispute は、その期間のもの。開いているケースと期限は、
    `now` の時点のもの。dispute を読めない人には、`disputes` は None。
    `false_positives` は alert の件数（alert は取引1件につき1件）: `closed_alerts` は期間内に閉じた
    ケースの alert、`fraud_alerts` と `false_alarms` は不正・誤検知として閉じたケースの alert（足すと
    `closed_alerts`）、`rate` は誤検知の割合。結果はケース単位で付けるので、ケースの結果を、そのケースの
    alert すべてに当てはめて数える（ADR 0031）。`cases.closed` は、ケースそのものの件数。
    用意していない期間には `ValueError`。
    """
    actor = access.require(connection, user_id, READ_CASES, "risk-overview")
    if days not in PERIODS:
        raise ValueError(f"the period must be one of {PERIODS} days")
    window = {"start": now - timedelta(days=days), "now": now}
    in_period = "BETWEEN %(start)s AND %(now)s"

    by_day = connection.execute(
        "SELECT (raised_at AT TIME ZONE 'UTC')::date, count(*) FILTER (WHERE band = 'high'), "  # noqa: S608
        f"count(*) FILTER (WHERE band = 'review') FROM metrics.alerts WHERE raised_at {in_period} "
        "GROUP BY 1 ORDER BY 1",
        window,
    ).fetchall()
    by_reason = connection.execute(
        "SELECT code, count(*) FROM metrics.alerts a, unnest(a.reason_codes) AS code "  # noqa: S608
        f"WHERE a.raised_at {in_period} AND code <> %(skip)s GROUP BY 1 ORDER BY 2 DESC, 1 LIMIT %(top)s",
        window | {"skip": NOT_A_REASON, "top": TOP_REASONS},
    ).fetchall()
    closed_alerts, fraud_alerts, false_alarms = connection.execute(
        "SELECT count(*), count(*) FILTER (WHERE outcome = 'fraud'), "  # noqa: S608
        "count(*) FILTER (WHERE outcome = 'false_alarm') FROM metrics.alerts "
        f"WHERE case_status = 'closed' AND closed_at {in_period}",
        window,
    ).fetchone()
    open_cases, unassigned, median_age = connection.execute(
        "SELECT count(*), count(*) FILTER (WHERE NOT assigned), "
        "percentile_cont(0.5) WITHIN GROUP (ORDER BY extract(epoch FROM %(now)s - opened_at) / 86400) "
        "FROM metrics.cases WHERE status = 'open'",
        window,
    ).fetchone()
    ages = dict(
        connection.execute(
            "SELECT CASE WHEN d < 1 THEN 1 WHEN d < 3 THEN 3 WHEN d < 7 THEN 7 WHEN d < 14 THEN 14 "
            "ELSE 0 END, "
            "count(*) FROM (SELECT extract(epoch FROM %(now)s - opened_at) / 86400 AS d FROM metrics.cases "
            "WHERE status = 'open') x GROUP BY 1",
            window,
        ).fetchall()
    )
    closed_fraud, closed_false, hours_to_close = connection.execute(
        "SELECT count(*) FILTER (WHERE outcome = 'fraud'), count(*) FILTER (WHERE outcome = 'false_alarm'), "  # noqa: S608
        "percentile_cont(0.5) WITHIN GROUP (ORDER BY extract(epoch FROM closed_at - last_alert_at) / 3600) "
        f"FROM metrics.cases WHERE status = 'closed' AND closed_at {in_period}",
        window,
    ).fetchone()
    disputes = None
    if actor.may(READ_DISPUTES):
        won, lost = connection.execute(
            "SELECT count(*) FILTER (WHERE status = 'won'), count(*) FILTER (WHERE status = 'lost') "  # noqa: S608
            f"FROM metrics.disputes WHERE received_at {in_period}",
            window,
        ).fetchone()
        deadlines = {"overdue": 0, "due_soon": 0, "later": 0}
        for item in work_queue(connection, now):
            deadlines[item.bucket] += 1
        disputes = {"won": won, "lost": lost, "win_rate": share(won, won + lost), **deadlines}
    release = releases.health(connection)
    model = drift.check(connection)

    high = sum(row[1] for row in by_day)
    review = sum(row[2] for row in by_day)
    return {
        "as_of": now.isoformat(),
        "days": days,
        "alerts": {
            "total": high + review,
            "high": high,
            "review": review,
            "by_day": [{"day": day.isoformat(), "high": h, "review": r} for day, h, r in by_day],
            "by_reason": [{"code": code, "alerts": alerts} for code, alerts in by_reason],
        },
        "false_positives": {
            "closed_alerts": closed_alerts,
            "fraud_alerts": fraud_alerts,
            "false_alarms": false_alarms,
            "rate": share(false_alarms, closed_alerts),
        },
        "cases": {
            "open": open_cases,
            "unassigned": unassigned,
            "median_age_days": None if median_age is None else round(float(median_age), 1),
            "by_age": [{"age": name, "cases": ages.get(limit or 0, 0)} for name, limit in AGES],
            "closed": {"fraud": closed_fraud, "false_alarm": closed_false},
            "median_hours_to_close": None if hours_to_close is None else round(float(hours_to_close), 1),
        },
        "disputes": disputes,
        "release": {
            "healthy": release["healthy"],
            "reason": release["reason"],
            "model_version": release["now"]["model_version"] if release["now"] else None,
            "rules_version": release["now"]["rules_version"] if release["now"] else None,
        },
        "model": model,
    }
