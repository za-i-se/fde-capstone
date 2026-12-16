"""Write the two Grafana dashboards (ops/grafana/dashboards/*.json) from the short descriptions below.

    uv run python scripts/build_dashboards.py          # write the files
    uv run python scripts/build_dashboards.py --check  # fail if the files are not what this script writes

A dashboard is a long JSON file in which most lines are layout. What matters in it is short: which
question a panel answers, and the query that answers it. Those are written here, once, and the
JSON is made from them. A test runs every SQL query as the role Grafana reads with, so a panel
cannot ask for something that role may not see, or for a column that is gone.

- **Risk**: the brief's risk metrics (alert volume, false positive rate, case age, dispute win
  rate, deadlines at risk). Counted from the database through the views of the schema `metrics`.
- **Operations**: the brief's operational dashboard (pipeline health, latency, error rates, token
  usage and cost). The live numbers come from Prometheus, the stored ones from the same views.

2つの Grafana のダッシュボード（ops/grafana/dashboards/*.json）を、下の短い記述から書き出す。

ダッシュボードは長い JSON のファイルで、ほとんどの行は配置のためのもの。大事なことは短い: panel が
どの問いに答えるか、そして、それに答えるクエリ。それをここに1回だけ書き、JSON はそこから作る。
テストが、すべての SQL のクエリを、Grafana が読むときの役割で実行する。だから、panel が、その役割に
見えないものや、なくなった列を求めることはできない。

- **Risk**: 課題文のリスクの指標（alert の件数、false positive rate、case の経過日数、dispute の勝率、
  危ない期限）。データベースから、schema `metrics` の view を通して数える。
- **Operations**: 課題文の運用のダッシュボード（パイプラインの健康、遅延、エラー率、トークンと費用）。
  いま動いている数字は Prometheus から、保存されている数字は同じ view から取る。
"""

import argparse
import json
import sys
from pathlib import Path

OUT = Path(__file__).resolve().parent.parent / "ops" / "grafana" / "dashboards"
DATABASE = {"type": "grafana-postgresql-datasource", "uid": "riskcopilot-postgres"}
PROMETHEUS = {"type": "prometheus", "uid": "riskcopilot-prometheus"}
TOPIC, GROUP = "transactions.v1", "scoring-worker"
GREEN, AMBER, RED, CALM = "green", "#d98a00", "#d64545", "#6e9fff"

# Events the worker has not committed yet: the length of the topic minus what its group has read.
# It comes from the broker, so it is there while the worker is not.
# worker がまだ確定していないイベントの数: トピックの長さから、グループが読んだ位置を引く。
# ブローカーから取るので、worker が止まっていても出る。
WAITING = (
    f'sum(redpanda_kafka_max_offset{{redpanda_topic="{TOPIC}"}}) - (sum(redpanda_kafka_consumer_group_'
    f'committed_offset{{redpanda_group="{GROUP}",redpanda_topic="{TOPIC}"}}) or vector(0))'
)
OPEN_AGE = "extract(epoch FROM k.now - c.opened_at) / 86400"


def sql(query: str, series: bool = False) -> dict:
    """One query to the database. `series`: rows are points in time, else a table.

    データベースへのクエリ1つ。`series`: 行を時系列の点として読む。そうでなければ表。
    """
    return {
        "datasource": DATABASE,
        "rawSql": " ".join(query.split()),
        "format": "time_series" if series else "table",
        "rawQuery": True,
        "editorMode": "code",
    }


def prom(expression: str, legend: str = "", instant: bool = False) -> dict:
    """One query to Prometheus. `instant`: the value now, else the values over the time range.

    Prometheus へのクエリ1つ。`instant`: いまの値。そうでなければ、時間の範囲の値。
    """
    target = {"datasource": PROMETHEUS, "expr": expression, "legendFormat": legend or "__auto"}
    return target | ({"instant": True, "range": False} if instant else {"instant": False, "range": True})


def panel(kind: str, title: str, targets: list[dict], width: int, height: int, **more) -> dict:
    """A panel before it has a place. `more`: description, unit, decimals, steps, mappings, options, custom.

    `steps` are colour thresholds: [(None, colour), (value, colour), ...].

    場所が決まる前の panel。`more`: 説明、単位、小数の桁、しきい値の色、値の読み替え、オプションなど。
    """
    defaults = {"custom": more.get("custom", {})}
    for key in ("unit", "decimals", "min", "max", "noValue"):
        if key in more:
            defaults[key] = more[key]
    if "steps" in more:
        steps = [{"color": colour, "value": value} for value, colour in more["steps"]]
        defaults["thresholds"] = {"mode": "absolute", "steps": steps}
        defaults["color"] = {"mode": "thresholds"}
    elif kind in ("stat", "bargauge"):
        # A plain count is neither good nor bad: one calm colour, so that red means something.
        # ただの件数は、良くも悪くもない: 落ち着いた色を1つ使う。赤に意味を持たせるため。
        defaults["color"] = {"mode": "fixed", "fixedColor": CALM}
    if "mappings" in more:
        defaults["mappings"] = more["mappings"]
    refs = [target | {"refId": chr(ord("A") + number)} for number, target in enumerate(targets)]
    return {
        "type": kind,
        "title": title,
        "description": more.get("description", ""),
        "datasource": targets[0]["datasource"],
        "targets": refs,
        "fieldConfig": {"defaults": defaults, "overrides": more.get("overrides", [])},
        "options": more.get("options", {}),
        "gridPos": {"w": width, "h": height},
    }


def stat(title: str, target: dict, width: int = 6, **more) -> dict:
    """One number, four to a row: at eight to a row the titles were cut ("Scoring wor...").

    数字1つ。1行に4つ: 1行に8つでは、題が切れていた（"Scoring wor..."）。
    """
    options = {
        "reduceOptions": {"calcs": ["lastNotNull"], "fields": "", "values": False},
        "colorMode": "value",
    }
    options |= {"graphMode": "none", "textMode": "auto"}
    return panel("stat", title, [target], width, 4, options=options, **more)


def over_time(title: str, targets: list[dict], width: int = 12, bars: bool = False, **more) -> dict:
    """Values over time, as lines or as stacked bars. / 時間に沿った値。線、または積み上げの棒。"""
    custom = (
        {"drawStyle": "bars", "fillOpacity": 70, "stacking": {"mode": "normal"}}
        if bars
        else {"fillOpacity": 8}
    )
    custom |= {"lineWidth": 1, "showPoints": "never"}
    options = {"legend": {"displayMode": "list", "placement": "bottom"}, "tooltip": {"mode": "multi"}}
    return panel("timeseries", title, targets, width, 8, custom=custom, options=options, **more)


def table(title: str, target: dict, width: int = 12, height: int = 8, **more) -> dict:
    """Rows as they come from the query. / クエリが返した行を、そのまま表にする。"""
    return panel("table", title, [target], width, height, options={"cellHeight": "sm"}, **more)


def bars(title: str, target: dict, width: int = 12, **more) -> dict:
    """One bar for each row: the first column names it, the second is its length.

    行ごとに棒を1本: 1列目が名前、2列目が長さ。
    """
    options = {
        "orientation": "horizontal",
        "displayMode": "basic",
        "showUnfilled": True,
        "valueMode": "color",
    }
    options |= {"reduceOptions": {"calcs": ["lastNotNull"], "fields": "", "values": True}}
    return panel("bargauge", title, [target], width, 8, options=options, **more)


def colours(**by_series: str) -> list[dict]:
    """Give named series a colour of their own, so that the same thing has the same colour everywhere.

    名前のついた系列に、決まった色を与える。同じものが、どこでも同じ色になるようにするため。
    """
    return [
        {
            "matcher": {"id": "byName", "options": name},
            "properties": [{"id": "color", "value": {"mode": "fixed", "fixedColor": colour}}],
        }
        for name, colour in by_series.items()
    ]


def lay_out(panels: list[dict]) -> list[dict]:
    """Give every panel an ID and a place: left to right, a new row when 24 columns are full.

    すべての panel に ID と場所を与える: 左から右へ並べ、24 列が埋まったら次の行へ。
    """
    x = y = tallest = 0
    for number, item in enumerate(panels, start=1):
        width, height = item["gridPos"]["w"], item["gridPos"]["h"]
        if x + width > 24:
            x, y, tallest = 0, y + tallest, 0
        item["id"], item["gridPos"] = number, {"x": x, "y": y, "w": width, "h": height}
        x, tallest = x + width, max(tallest, height)
    return panels


def dashboard(uid: str, title: str, description: str, start: str, refresh: str, panels: list[dict]) -> dict:
    """A whole dashboard in the form Grafana reads from a file.

    Grafana がファイルから読む形の、ダッシュボード全体。
    """
    return {
        "uid": uid,
        "title": title,
        "description": description,
        "tags": ["riskcopilot"],
        "timezone": "utc",
        "schemaVersion": 41,
        "editable": False,
        "graphTooltip": 1,
        "refresh": refresh,
        "time": {"from": start, "to": "now"},
        "panels": lay_out(panels),
    }


UP = [
    {"type": "value", "options": {"1": {"text": "Up", "color": GREEN}, "0": {"text": "Down", "color": RED}}},
    {"type": "special", "options": {"match": "null", "result": {"text": "Not seen", "color": RED}}},
]


def risk() -> dict:
    """The risk board: are the alerts right, is the work keeping up, are deadlines at risk.

    リスクの画面: alert は正しいか、仕事は追いついているか、期限は危なくないか。
    """
    win_rate = (
        "round(100.0 * count(*) FILTER (WHERE status = 'won') "
        "/ nullif(count(*) FILTER (WHERE status IN ('won', 'lost')), 0), 1)"
    )
    return dashboard(
        "riskcopilot-risk",
        "Risk",
        "Alert volume, false positive rate, case age, dispute win rate and deadlines at risk. "
        "Counted from the database through the views of the schema metrics.",
        "now-60d",
        "1m",
        [
            stat(
                "Alerts",
                sql("SELECT count(*) FROM metrics.alerts WHERE $__timeFilter(raised_at)"),
                unit="short",
            ),
            stat(
                "False positives",
                sql(
                    "SELECT round(100.0 * count(*) FILTER (WHERE outcome = "
                    "'false_alarm') / nullif(count(*), 0), 1) "
                    "FROM metrics.alerts WHERE case_status = 'closed' AND $__timeFilter(closed_at)"
                ),
                unit="percent",
                steps=[(None, GREEN), (20, AMBER), (35, RED)],
                description="False positive rate: alerts of cases closed as a false alarm, among the alerts "
                "of all closed cases.",
            ),
            stat("Open cases", sql("SELECT count(*) FROM metrics.cases WHERE status = 'open'"), unit="short"),
            stat(
                "Median case age",
                sql(
                    f"SELECT percentile_cont(0.5) WITHIN GROUP (ORDER BY {OPEN_AGE}) "
                    "FROM metrics.cases c CROSS JOIN metrics.clock k WHERE c.status = 'open'"
                ),
                unit="d",
                decimals=1,
            ),
            stat(
                "Win rate",
                sql(f"SELECT {win_rate} FROM metrics.disputes WHERE $__timeFilter(received_at)"),
                unit="percent",
                steps=[(None, RED), (40, AMBER), (50, GREEN)],
                description="Dispute win rate: disputes won, among those decided.",
            ),
            stat(
                "Overdue",
                sql("SELECT coalesce(sum(disputes), 0) FROM metrics.deadlines WHERE bucket = 'overdue'"),
                steps=[(None, GREEN), (1, RED)],
                description="Open disputes past their response deadline, with no response sent.",
            ),
            stat(
                "Release",
                sql("SELECT count(*) FROM metrics.release_health WHERE unhealthy"),
                mappings=[
                    {
                        "type": "value",
                        "options": {
                            "0": {"text": "Healthy", "color": GREEN},
                            "1": {"text": "Alerting more", "color": RED},
                        },
                    }
                ],
                description="Unhealthy when the release that scores now raises alerts at twice the share "
                "of the release before it, or more (ADR 0029).",
            ),
            stat(
                "Due in 48 h",
                sql("SELECT coalesce(sum(disputes), 0) FROM metrics.deadlines WHERE bucket = 'due_soon'"),
                steps=[(None, GREEN), (1, AMBER)],
            ),
            over_time(
                "Alerts a day, by band",
                [
                    sql(
                        "SELECT date_trunc('day', raised_at) AS time, band AS metric, count(*) AS alerts "
                        "FROM metrics.alerts WHERE $__timeFilter(raised_at) GROUP BY 1, 2 ORDER BY 1",
                        series=True,
                    )
                ],
                bars=True,
                overrides=colours(high=RED, review=AMBER),
            ),
            bars(
                "Alerts by reason",
                sql(
                    "SELECT code AS reason, count(*) AS alerts FROM metrics.alerts a, "
                    "unnest(a.reason_codes) AS code "
                    "WHERE $__timeFilter(a.raised_at) AND code <> 'M_TRANSACTION_TYPE' "
                    "GROUP BY 1 ORDER BY 2 DESC LIMIT 10"
                ),
                description="The rules and model reasons named on the alerts; an alert can name several.",
            ),
            table(
                "Releases: share of transactions alerted, and false positives",
                sql(
                    "SELECT s.model_version AS model, s.rules_version AS rules, s.scored, s.alerted_pct, "
                    "a.closed_alerts, a.false_positive_pct FROM ("
                    " SELECT model_version, rules_version, count(*) AS scored, min(scored_at) AS first_at, "
                    " round(100.0 * count(*) FILTER (WHERE band <> 'none') / count(*), 2) AS alerted_pct "
                    " FROM metrics.scores GROUP BY 1, 2) s LEFT JOIN ("
                    " SELECT model_version, rules_version, count(*) AS closed_alerts, "
                    " round(100.0 * count(*) FILTER (WHERE outcome = 'false_alarm') / "
                    "count(*), 1) AS false_positive_pct "
                    " FROM metrics.alerts WHERE case_status = 'closed' GROUP BY 1, 2) a "
                    "USING (model_version, rules_version) ORDER BY s.first_at DESC"
                ),
                description="A release is code, model and rules. A release that alerts far more often "
                "than the one before it is a bad release (ADR 0029).",
            ),
            bars(
                "Open cases by age",
                sql(
                    "SELECT age, cases FROM (SELECT CASE WHEN d < 1 THEN 'under 1 day' "
                    "WHEN d < 3 THEN '1 to 3 days' "
                    "WHEN d < 7 THEN '3 to 7 days' WHEN d < 14 THEN '7 to 14 days' ELSE "
                    "'over 14 days' END AS age, "
                    "min(d) AS first, count(*) AS cases FROM ("
                    f" SELECT {OPEN_AGE} AS d FROM metrics.cases c CROSS JOIN "
                    f"metrics.clock k WHERE c.status = 'open') x "
                    "GROUP BY 1) y ORDER BY first"
                ),
            ),
            over_time(
                "Cases closed a day, by outcome",
                [
                    sql(
                        "SELECT date_trunc('day', closed_at) AS time, outcome AS metric, count(*) AS cases "
                        "FROM metrics.cases WHERE status = 'closed' AND "
                        "$__timeFilter(closed_at) GROUP BY 1, 2 ORDER BY 1",
                        series=True,
                    )
                ],
                bars=True,
                overrides=colours(fraud=RED, false_alarm=CALM),
            ),
            over_time(
                "Dispute win rate, by week received",
                [
                    sql(
                        f"SELECT date_trunc('week', received_at) AS time, {win_rate} AS win_rate "
                        "FROM metrics.disputes WHERE $__timeFilter(received_at) GROUP BY 1 "
                        "HAVING count(*) FILTER (WHERE status IN ('won', 'lost')) > 0 ORDER BY 1",
                        series=True,
                    )
                ],
                unit="percent",
                min=0,
                max=100,
            ),
            over_time(
                "Model quality, by week",
                [
                    sql(
                        "SELECT week AS time, 100 * alert_precision AS precision FROM "
                        "metrics.model_quality_by_week "
                        "WHERE judged_alerts >= 100 AND $__timeFilter(week) ORDER BY 1",
                        series=True,
                    ),
                    sql(
                        "SELECT week AS time, 100 * chargeback_recall AS recall FROM "
                        "metrics.model_quality_by_week "
                        "WHERE confirmed_fraud > 0 AND $__timeFilter(week) ORDER BY 1",
                        series=True,
                    ),
                ],
                unit="percent",
                min=0,
                max=100,
                description="Precision: alerts of the week whose case was closed as fraud, among those "
                "judged. "
                "Recall: fraud confirmed by a chargeback that had raised an alert. Floors: 40% and 80%.",
            ),
            table(
                "Model quality against the floors",
                sql(
                    "SELECT precision_weeks_judged AS weeks_judged, 100 * "
                    "precision_lowest AS precision_lowest_pct, "
                    "precision_below_floor, recall_confirmed_fraud AS confirmed_fraud, "
                    "100 * recall AS recall_pct, "
                    "recall_below_floor FROM metrics.model_quality_floor"
                ),
                description="The two newest weeks with 100 judged alerts against the precision floor of 40%; "
                "the four newest weeks with confirmed fraud against the recall floor of 80%.",
            ),
            table(
                "Deadlines of open disputes",
                sql(
                    "SELECT bucket, disputes, amount FROM metrics.deadlines "
                    "ORDER BY CASE bucket WHEN 'overdue' THEN 0 WHEN 'due_soon' THEN 1 ELSE 2 END"
                ),
                width=8,
                height=6,
                description="The same rule as the dispute work queue: overdue, due within 48 hours, later.",
            ),
            table(
                "Open disputes by reason category",
                sql(
                    "SELECT category, count(*) AS open, sum(amount) AS amount FROM metrics.disputes "
                    "WHERE status = 'open' GROUP BY 1 ORDER BY 2 DESC"
                ),
                width=8,
                height=6,
            ),
            table(
                "Fraud rings",
                sql(
                    "SELECT status, count(*) AS rings, sum(customers) AS customers, sum(alerts) AS alerts "
                    "FROM metrics.rings WHERE status <> 'merged' GROUP BY 1 ORDER BY 2 DESC"
                ),
                width=8,
                height=6,
            ),
        ],
    )


def operations() -> dict:
    """The operations board: is the pipeline healthy, how fast, how many errors, what does the model cost.

    運用の画面: パイプラインは健康か、どれだけ速いか、エラーはどれだけか、モデルにいくらかかるか。
    """
    events = "riskcopilot_worker_events_total"
    waits = "riskcopilot_worker_event_to_commit_seconds_bucket"
    requests = "riskcopilot_api_request_seconds"
    quantiles = [
        prom(f"histogram_quantile({share}, sum by (le) (rate({waits}[1m])))", name)
        for share, name in ((0.5, "P50"), (0.95, "P95"), (0.99, "P99"))
    ]
    return dashboard(
        "riskcopilot-operations",
        "Operations",
        "Pipeline health, latency, error rates, token usage and cost. Live numbers from Prometheus, "
        "stored ones from the database through the views of the schema metrics.",
        "now-3h",
        "10s",
        [
            stat("API", prom('max(up{job="api"})', instant=True), width=6, mappings=UP),
            stat("Scoring worker", prom('max(up{job="worker"})', instant=True), width=6, mappings=UP),
            stat(
                "Events waiting",
                prom(WAITING, instant=True),
                width=6,
                unit="short",
                steps=[(None, GREEN), (1000, AMBER), (10000, RED)],
                description="Events on the stream that the worker has not committed yet. From the broker.",
            ),
            stat(
                "Stored a second",
                prom(f'sum(rate({events}{{outcome="stored"}}[1m]))', instant=True),
                width=6,
                unit="short",
                decimals=0,
                noValue="0",
            ),
            stat(
                "Score wait, P95",
                prom(f"histogram_quantile(0.95, sum by (le) (rate({waits}[1m])))", instant=True),
                width=6,
                unit="s",
                steps=[(None, GREEN), (0.1, AMBER), (2, RED)],
                noValue="idle",
                description="Seconds from an event being put on the stream to its transaction and score "
                "being committed. The target is under 100 ms.",
            ),
            stat(
                "Dead letters",
                prom(f'sum(increase({events}{{outcome="dead_letter"}}[$__range]))', instant=True),
                width=6,
                unit="short",
                decimals=0,
                steps=[(None, GREEN), (1, AMBER)],
                noValue="0",
            ),
            stat(
                "API errors",
                prom(
                    f'100 * sum(rate({requests}_count{{status=~"5.."}}[5m])) '
                    f"/ sum(rate({requests}_count[5m]))",
                    instant=True,
                ),
                width=6,
                unit="percent",
                decimals=1,
                steps=[(None, GREEN), (1, AMBER), (5, RED)],
                noValue="0",
                description="Share of API requests answered with a 5xx status in the last five minutes.",
            ),
            stat(
                "Model cost",
                sql("SELECT coalesce(sum(usd), 0) FROM metrics.llm_calls WHERE $__timeFilter(called_at)"),
                width=6,
                unit="currencyUSD",
                decimals=4,
            ),
            over_time(
                "Events a second, by what became of them",
                [prom(f"sum by (outcome) (rate({events}[1m]))", "{{outcome}}")],
                width=8,
                unit="short",
                overrides=colours(stored=GREEN, duplicate=CALM, dead_letter=RED),
            ),
            over_time("Event to stored score", quantiles, width=8, unit="s"),
            over_time("Events waiting", [prom(WAITING, "waiting")], width=8, unit="short"),
            over_time(
                "API requests a second, by route",
                [prom(f"sum by (route) (rate({requests}_count[1m]))", "{{route}}")],
                width=8,
                unit="reqps",
            ),
            over_time(
                "API seconds, P95 by route",
                [
                    prom(
                        f"histogram_quantile(0.95, sum by (le, route) (rate({requests}_bucket[5m])))",
                        "{{route}}",
                    )
                ],
                width=8,
                unit="s",
            ),
            over_time(
                "API answers a second, by status",
                [prom(f"sum by (status) (rate({requests}_count[1m]))", "{{status}}")],
                width=8,
                unit="reqps",
                bars=True,
            ),
            table(
                "Model calls by purpose",
                sql(
                    "SELECT purpose, count(*) AS calls, "
                    "round(100.0 * count(*) FILTER (WHERE outcome <> 'ok') / count(*), 1) AS failed_pct, "
                    "round((percentile_cont(0.5) WITHIN GROUP (ORDER BY seconds) FILTER "
                    "(WHERE outcome = 'ok'))::numeric, 2)"
                    " AS p50_s, "
                    "round((percentile_cont(0.95) WITHIN GROUP (ORDER BY seconds) FILTER "
                    "(WHERE outcome = 'ok'))::numeric, 2)"
                    " AS p95_s, "
                    "sum(input_tokens) AS input_tokens, sum(output_tokens) AS output_tokens, "
                    "round(sum(usd)::numeric, 4) AS usd FROM metrics.llm_calls "
                    "WHERE $__timeFilter(called_at) GROUP BY 1 ORDER BY 2 DESC"
                ),
                description="Tokens are turned into dollars with the list prices in metrics.model_prices.",
            ),
            over_time(
                "Model calls, by outcome",
                [
                    sql(
                        "SELECT $__timeGroup(called_at, '10m') AS time, outcome AS metric, count(*) AS calls "
                        "FROM metrics.llm_calls WHERE $__timeFilter(called_at) GROUP BY 1, 2 ORDER BY 1",
                        series=True,
                    )
                ],
                bars=True,
            ),
            bars(
                "Refused, by what was asked",
                sql(
                    "SELECT action, count(*) AS refused FROM metrics.audit_outcomes "
                    "WHERE outcome = 'denied' AND $__timeFilter(occurred_at) GROUP BY 1 "
                    "ORDER BY 2 DESC LIMIT 10"
                ),
                width=8,
                description="Refusals recorded in the audit log: access denied, unmask refused, "
                "approvals refused.",
            ),
            bars(
                "Security events, by kind",
                sql(
                    "SELECT kind, count(*) AS events FROM metrics.security_events "
                    "WHERE $__timeFilter(occurred_at) GROUP BY 1 ORDER BY 2 DESC LIMIT 10"
                ),
                width=8,
                description="Sensitive values blocked on their way in or out, and instructions removed "
                "from text.",
            ),
            table(
                "Stored and scored",
                sql(
                    "SELECT transactions, unscored, newest_stored, newest_scored, failed_runs, stuck_runs "
                    "FROM metrics.pipeline"
                ),
                width=8,
                description="A stored transaction always has a score: unscored should be 0.",
            ),
            table(
                "Ingestion runs",
                sql(
                    "SELECT source, status, started_at, records_read, inserted, duplicates, rejected "
                    "FROM metrics.ingestion_runs ORDER BY started_at DESC LIMIT 30"
                ),
                height=7,
            ),
            table(
                "Releases running",
                prom("riskcopilot_release_info", instant=True) | {"format": "table"},
                height=7,
                overrides=[
                    {
                        "matcher": {"id": "byRegexp", "options": "^(Time|Value|__name__|instance|job)$"},
                        "properties": [{"id": "custom.hidden", "value": True}],
                    }
                ],
                description="The model, the rules and the commit each process says it runs.",
            ),
        ],
    )


BOARDS = {"risk.json": risk, "operations.json": operations}


def queries() -> list[tuple[str, str, str]]:
    """Every SQL query of the two boards as (board, panel title, query).

    2つの画面の、すべての SQL のクエリ。
    """
    found = []
    for name, build in BOARDS.items():
        for item in build()["panels"]:
            found.extend(
                (name, item["title"], target["rawSql"]) for target in item["targets"] if "rawSql" in target
            )
    return found


def rendered() -> dict[str, str]:
    """The text of each dashboard file as this script writes it. / このスクリプトが書く、各ファイルの文章。"""
    return {name: json.dumps(build(), indent=2, ensure_ascii=False) + "\n" for name, build in BOARDS.items()}


def stale() -> list[str]:
    """The dashboard files that are missing or differ from what this script writes.

    ないファイル、または、このスクリプトが書く内容と違うファイル。
    """
    return [
        name
        for name, text in rendered().items()
        if not (OUT / name).exists() or (OUT / name).read_text(encoding="utf-8") != text
    ]


def main() -> int:
    """Write the dashboard files, or with --check compare them with what would be written.

    ダッシュボードのファイルを書く。--check を付けると、書くはずの内容と比べる。
    """
    parser = argparse.ArgumentParser(description="Write the Grafana dashboards.")
    parser.add_argument(
        "--check", action="store_true", help="fail if a file differs from what this script writes"
    )
    args = parser.parse_args()
    if args.check:
        differing = stale()
        if differing:
            print(f"out of date: {', '.join(differing)} (run scripts/build_dashboards.py)")
            return 1
        print("dashboards are up to date")
        return 0
    OUT.mkdir(parents=True, exist_ok=True)
    for name, text in rendered().items():
        (OUT / name).write_text(text, encoding="utf-8")
    print(f"wrote {', '.join(BOARDS)} to {OUT}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
