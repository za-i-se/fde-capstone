"""Monitoring: the role a dashboard reads with, the views it reads, and the numbers the processes give out.

監視: ダッシュボードが読むときの役割、読む view、そしてプロセスが自分について出す数字。
"""

import json
import re
import secrets
import socket
from datetime import UTC, datetime, timedelta
from pathlib import Path

import psycopg
import pytest
import yaml
from prometheus_client import generate_latest
from psycopg import sql
from psycopg.conninfo import make_conninfo

from riskcopilot.access.control import Access
from riskcopilot.disputes.deadlines import work_queue
from riskcopilot.monitoring import metrics, releases
from riskcopilot.monitoring.overview import PERIODS, risk_overview
from riskcopilot.monitoring.reader import CONNECTION_LIMIT, ensure_reader
from riskcopilot.protection.text import remaining_shapes
from riskcopilot.protection.tokens import Kind
from scripts import build_dashboards
from tests.monitoring.test_releases import newer_release
from training import copilot_evaluation, draft_evaluation

NOW = datetime(2026, 12, 2, tzinfo=UTC)

# Every view of the schema and the columns it may hold. A new column fails the test until it is
# written here, which is the moment to ask whether a dashboard should see it.
# schema のすべての view と、持ってよい列。新しい列は、ここに書くまでテストが落ちる。そのときが、
# 「ダッシュボードに見せてよいか」を考えるとき。
COLUMNS = {
    "clock": {"now"},
    "alerts": {
        "raised_at", "band", "reason_codes", "status", "model_version", "rules_version", "case_status",
        "outcome", "closed_at", "simulated",
    },
    "scores": {"scored_at", "band", "model_version", "rules_version"},
    "cases": {
        "status", "opened_at", "last_alert_at", "closed_at", "outcome", "alerts", "max_score", "assigned",
        "in_ring", "simulated",
    },
    "rings": {"status", "customers", "transactions", "alerts", "merchants", "first_seen", "last_seen"},
    "disputes": {
        "network", "reason_code", "category", "payment_method", "status", "received_at", "due_at",
        "responded_at", "amount", "currency", "representment_sent",
    },
    "deadlines": {"bucket", "disputes", "amount"},
    "actions": {
        "action_type", "status", "required_approvals", "requires_level2", "proposed_at", "decided_at",
        "executed_at", "verified_at", "reversed_at",
    },
    "llm_calls": {
        "called_at", "purpose", "model", "outcome", "input_tokens", "output_tokens", "seconds", "usd",
    },
    "model_prices": {"model", "usd_per_million_input", "usd_per_million_output", "as_of"},
    "transactions": {"ingested_at", "channel", "payment_method", "txn_kind"},
    "ingestion_runs": {
        "source", "status", "started_at", "finished_at", "records_read", "inserted", "updated",
        "duplicates", "rejected",
    },
    "rejected_records": {"source", "started_at", "error_kind"},
    "security_events": {"occurred_at", "kind", "source"},
    "audit_outcomes": {"occurred_at", "action", "outcome"},
    "pipeline": {"newest_stored", "newest_scored", "transactions", "unscored", "failed_runs", "stuck_runs"},
    "model_quality_by_week": {
        "week", "alerts", "judged_alerts", "fraud_alerts", "alert_precision", "confirmed_fraud",
        "confirmed_fraud_alerted", "chargeback_recall",
    },
    "model_quality_floor": {
        "precision_weeks_judged", "precision_lowest", "precision_highest", "precision_below_floor",
        "recall_confirmed_fraud", "recall", "recall_below_floor",
    },
    "scores_by_week_and_step": {"week", "step", "scores"},
    "release_health": {
        "model_version", "rules_version", "scored", "share", "last_at", "share_before", "unhealthy",
    },
}  # fmt: skip

# What names a record or a person in this system: tokens, and the IDs of customers, transactions,
# merchants, disputes, evidence and users.
# このシステムで、記録や人を名指しするもの: トークンと、顧客・取引・加盟店・dispute・evidence・利用者の ID。
IDENTIFIERS = re.compile(
    r"\b(?:" + "|".join(kind.value for kind in Kind) + r")_[a-z0-9]{8,}"
    r"|\bCUST-\d+|\bT-\d{5,}|\bM-\d{4,}|\bEV-\d+|\bu-[a-z]+\d*-\d+"
)


@pytest.fixture(scope="module")
def reader(loaded, database):
    """A connection as the reader role of the loaded test database; the role is removed afterwards.

    取り込み済みのテスト用のデータベースへの、読む役割での接続。役割は、あとで消す。
    """
    role, password = f"{database['app_role']}_metrics", secrets.token_urlsafe(16)
    ensure_reader(database["owner"], role, password, NOW)
    with psycopg.connect(make_conninfo(database["owner"], user=role, password=password)) as connection:
        yield connection
    with psycopg.connect(database["owner"], autocommit=True) as owner:
        owner.execute(sql.SQL("DROP OWNED BY {}").format(sql.Identifier(role)))
        owner.execute(sql.SQL("DROP ROLE {}").format(sql.Identifier(role)))


def role_of(connection) -> str:
    """The role a connection is logged in as. / 接続がログインしている役割。"""
    return connection.execute("SELECT current_user").fetchone()[0]


def test_reader_role_is_denied_every_table_and_every_privileged_function(reader, loaded):
    """It reads the views of `metrics`, and nothing else in the database: no table, no vault, no function.

    Checked twice: by asking the database what the role may do, and by trying.

    `metrics` の view は読める。データベースのほかのものは、何も読めない: 表も、vault も、関数も。

    2通りで確かめる: 役割に何が許されているかをデータベースに尋ねる。そして、実際に試す。
    """
    role = role_of(reader)
    readable = loaded.execute(
        "SELECT n.nspname || '.' || c.relname FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace "
        "WHERE c.relkind IN ('r', 'v', 'm', 'p') AND n.nspname NOT IN ('pg_catalog', 'information_schema') "
        "AND n.nspname NOT LIKE 'pg\\_%%' "
        "AND has_table_privilege(%s, c.oid, 'SELECT, INSERT, UPDATE, DELETE')",
        (role,),
    ).fetchall()
    callable_ = loaded.execute(
        "SELECT p.proname FROM pg_proc p JOIN pg_namespace n ON n.oid = p.pronamespace "
        "WHERE n.nspname NOT IN ('pg_catalog', 'information_schema') AND p.prosecdef "
        "AND has_function_privilege(%s, p.oid, 'EXECUTE')",
        (role,),
    ).fetchall()
    loaded.rollback()

    assert {name for (name,) in readable} == {f"metrics.{view}" for view in COLUMNS}
    assert callable_ == []
    for statement in (
        "SELECT * FROM public.transactions LIMIT 1",
        "SELECT * FROM public.cases LIMIT 1",
        "SELECT * FROM vault.entries LIMIT 1",
        "SELECT * FROM public.users LIMIT 1",
        "SELECT * FROM public.audit_log LIMIT 1",
        "SELECT * FROM public.dashboard_clock",
        "SELECT * FROM public.close_case('u-analyst-1', 1, 'fraud', now())",
        "UPDATE public.model_prices SET usd_per_million_input = 0",
        "INSERT INTO metrics.model_prices VALUES ('free', 0, 0, now())",
        "CREATE TABLE metrics.mine (x int)",
        "CREATE TABLE public.mine (x int)",
    ):
        with pytest.raises((psycopg.errors.InsufficientPrivilege, psycopg.errors.ReadOnlySqlTransaction)):
            reader.execute(statement)
        reader.rollback()
    limits = loaded.execute(
        "SELECT rolconnlimit, rolsuper, rolcreaterole FROM pg_roles WHERE rolname = %s", (role,)
    )
    assert limits.fetchone() == (CONNECTION_LIMIT, False, False)
    assert reader.execute("SHOW default_transaction_read_only").fetchone() == ("on",)
    assert reader.execute("SHOW statement_timeout").fetchone() == ("5s",)
    reader.rollback()
    loaded.rollback()


def test_no_view_of_the_metrics_schema_leaks_a_column_outside_the_list(reader):
    """The views are exactly the listed ones, each with exactly the listed columns.

    view は、一覧にあるものだけ。列も、一覧にあるものだけ。
    """
    found = {}
    for view, column in reader.execute(
        "SELECT table_name, column_name FROM information_schema.columns WHERE table_schema = 'metrics'"
    ):
        found.setdefault(view, set()).add(column)
    reader.rollback()

    assert found == COLUMNS


def test_rows_of_the_metrics_views_leak_no_token_no_identifier_and_no_personal_value(reader, loaded):
    """Every row of every view, read as the dashboard would: nothing that names a record or a person.

    The same data does hold such values behind the views, so the check can fail.

    すべての view のすべての行を、ダッシュボードと同じように読む: 記録や人を名指しするものは、何もない。

    同じデータは、view の裏では、そういう値を持っている。だから、この検査は、落ちることがある検査である。
    """
    rows_read, offending = 0, []
    for view in COLUMNS:
        rows = reader.execute(sql.SQL("SELECT * FROM metrics.{}").format(sql.Identifier(view))).fetchall()
        rows_read += len(rows)
        text = "\n".join(" | ".join(str(value) for value in row) for row in rows)
        if IDENTIFIERS.search(text) or remaining_shapes(text[:200_000]):
            offending.append(view)
    reader.rollback()
    behind = loaded.execute(
        "SELECT concat_ws(' ', t.txn_id, t.customer_ref, t.merchant_id, t.email_token) "
        "FROM transactions t LIMIT 5"
    ).fetchall()
    loaded.rollback()

    assert offending == [] and rows_read > 1000
    assert all(len(IDENTIFIERS.findall(row[0])) >= 3 for row in behind)


def test_dashboard_clock_is_the_applications_clock_and_deadlines_match_the_work_queue(reader, loaded):
    """The view counts overdue, due soon and later exactly as the dispute queue does at the same "now".

    view は、期限切れ・48 時間以内・それ以降を、同じ「いま」での dispute の待ち行列と、まったく同じに数える。
    """
    queue = work_queue(loaded, NOW)
    loaded.rollback()
    expected = {}
    for item in queue:
        expected[item.bucket] = expected.get(item.bucket, 0) + 1
    counted = dict(reader.execute("SELECT bucket, disputes FROM metrics.deadlines").fetchall())
    clock = reader.execute("SELECT now FROM metrics.clock").fetchone()[0]
    reader.rollback()

    assert clock == NOW
    assert counted == expected and sum(counted.values()) > 10 and len(counted) >= 2


def test_false_positive_rate_and_cost_are_counted_from_the_views_as_they_are_from_the_tables(loaded):
    """Two cases closed, one each way, and three model calls: the views give the same counts and money.

    ケースを2件、それぞれ別の outcome で閉じ、モデルを3回呼ぶ: view は、同じ件数と同じ金額を返す。
    """
    try:
        loaded.execute(
            "INSERT INTO users (user_id, display_name) VALUES ('u-analyst-1', 'A'), ('u-sim-analyst-1', 'S') "
            "ON CONFLICT DO NOTHING"
        )
        (fraud, fraud_alerts), (false_alarm, false_alarms) = loaded.execute(
            "SELECT case_id, alerts FROM cases ORDER BY alerts DESC, case_id LIMIT 2"
        ).fetchall()
        closing = ((fraud, "fraud", "u-analyst-1"), (false_alarm, "false_alarm", "u-sim-analyst-1"))
        for case_id, outcome, analyst in closing:
            loaded.execute("UPDATE cases SET assigned_to = %s WHERE case_id = %s", (analyst, case_id))
            assert loaded.execute(
                "SELECT closed FROM close_case(%s, %s, %s, %s)", (analyst, case_id, outcome, NOW)
            ).fetchone() == (True,)
        loaded.execute(
            "INSERT INTO llm_calls (called_at, purpose, subject_ref, model, outcome, input_tokens, "
            "output_tokens, seconds, detail) VALUES "
            "(now(), 'copilot_chat', 'x', 'gpt-6-luna', 'ok', 1000000, 200000, 2.0, ''), "
            "(now(), 'copilot_chat', 'x', 'gpt-6-luna', 'ok', 500000, 0, 1.0, ''), "
            "(now(), 'copilot_chat', 'x', 'unpriced-model', 'ok', 900, 100, 1.0, '')"
        )
        rate = loaded.execute(
            "SELECT count(*) FILTER (WHERE outcome = 'false_alarm'), count(*), "
            "count(*) FILTER (WHERE simulated) FROM metrics.alerts WHERE case_status = 'closed'"
        ).fetchone()
        cases = loaded.execute(
            "SELECT outcome, simulated, alerts, closed_at FROM metrics.cases "
            "WHERE status = 'closed' ORDER BY 1"
        ).fetchall()
        money = loaded.execute(
            "SELECT round(sum(usd)::numeric, 4), count(*), count(usd) FROM metrics.llm_calls"
        ).fetchone()
        prices = loaded.execute(
            "SELECT model, usd_per_million_input, usd_per_million_output FROM metrics.model_prices"
        ).fetchall()
    finally:
        loaded.rollback()

    assert rate == (false_alarms, fraud_alerts + false_alarms, false_alarms)
    assert cases == [("false_alarm", True, false_alarms, NOW), ("fraud", False, fraud_alerts, NOW)]
    assert money == (round(1.0 * 0.10 + 0.2 * 0.50 + 0.5 * 0.10, 4), 3, 2)
    listed = {model: (float(price_in), float(price_out)) for model, price_in, price_out in prices}
    assert listed == copilot_evaluation.PRICE_PER_MILLION == draft_evaluation.PRICE_PER_MILLION


def test_api_request_is_counted_under_its_route_as_written_and_an_unknown_address_under_one_name():
    """Labels are fixed words: the route with its placeholder, a status, a method from a short list.

    ラベルは、決まった言葉だけ: プレースホルダーつきの route、状態、短い一覧にあるメソッド。
    """

    def counted(method, route, status):
        """How many requests were counted under these labels. / このラベルで数えたリクエストの数。"""
        labels = {"method": method, "route": route, "status": status}
        return metrics.REGISTRY.get_sample_value("riskcopilot_api_request_seconds_count", labels) or 0

    series = (
        ("GET", "/api/cases/{case_id}", "200"),
        ("GET", "unmatched", "404"),
        ("other", "unmatched", "405"),
    )
    before = [counted(*labels) for labels in series]
    metrics.observe_request("GET", "/api/cases/{case_id}", 200, 0.02)
    metrics.observe_request("GET", "", 404, 0.001)
    metrics.observe_request("T-0000001", "", 405, 0.001)

    after = [counted(*labels) for labels in series]
    assert [b - a for a, b in zip(before, after, strict=True)] == [1, 1, 1]


def test_port_for_the_numbers_is_not_opened_without_being_asked_and_a_taken_port_stops_nothing():
    """No port: nothing is served. A port another process holds: said once, and the process carries on.

    ポートの指定なし: 何も出さない。別のプロセスが使っているポート: 1回そう言って、プロセスは続ける。
    """
    with socket.socket() as taken:
        taken.bind(("127.0.0.1", 0))
        taken.listen()
        busy = taken.getsockname()[1]

        assert metrics.serve(None) is False
        assert metrics.serve(busy) is False


def test_worker_counts_every_event_by_what_became_of_it_and_how_long_it_waited():
    """Stored, duplicate, set aside, alerts, commits and the wait from publication to commit.

    保存、重複、脇に置いたもの、alert、確定の回数、そして、置かれてから確定までの待ち時間。
    """
    from riskcopilot.stream.bus import Message

    def value(name, **labels):
        """The current value of one series. / 系列1つの、いまの値。"""
        return metrics.REGISTRY.get_sample_value(name, labels) or 0

    names = (
        ("riskcopilot_worker_events_total", {"outcome": "stored"}),
        ("riskcopilot_worker_events_total", {"outcome": "duplicate"}),
        ("riskcopilot_worker_events_total", {"outcome": "dead_letter"}),
        ("riskcopilot_worker_events_total", {"outcome": "other"}),
        ("riskcopilot_worker_alerts_total", {}),
        ("riskcopilot_worker_commits_total", {}),
        ("riskcopilot_worker_event_to_commit_seconds_count", {}),
        ("riskcopilot_worker_event_to_commit_seconds_bucket", {"le": "5.0"}),
    )
    before = [value(name, **labels) for name, labels in names]
    worker = metrics.WorkerMetrics()
    for outcome, alert in (("stored", True), ("stored", False), ("duplicate", False), ("dead_letter", False)):
        worker.event(outcome, alert)
    worker.event("CUST-00000001")
    published = int((datetime.now(UTC) - timedelta(seconds=2)).timestamp() * 1000)
    worker.committed([Message("t", "k", b"", 0, 0, (), published), Message("t", "k", b"", 0, 1)])
    after = [value(name, **labels) for name, labels in names]

    assert [b - a for a, b in zip(before, after, strict=True)] == [2, 1, 1, 1, 1, 1, 1, 1]
    exposed = generate_latest(metrics.REGISTRY).decode()
    assert "CUST-" not in exposed and "T-0000001" not in exposed
    assert value("riskcopilot_worker_last_commit_timestamp_seconds") > published / 1000


def test_release_health_view_gives_the_verdict_of_the_check_it_copies(loaded):
    """One release, a later one that alerts as often, and one that alerts on every second transaction.

    The view and the Python check agree each time, on the verdict and on the shares.

    リリースが1つのとき、同じ頻度で alert を出す次のリリース、2件に1件で alert を出すリリース。

    view と Python の検査は、毎回、判定も割合も一致する。
    """
    seen = []
    for later in (None, (600, 5), (600, 2), (100, 2)):
        if later:
            newer_release(loaded, *later)
        checked = releases.health(loaded)
        viewed = loaded.execute(
            "SELECT rules_version, scored, share, share_before, unhealthy FROM metrics.release_health"
        ).fetchall()
        loaded.rollback()
        before = checked["before"]["share"] if checked["before"] else None
        expected = (
            checked["now"]["rules_version"],
            checked["now"]["scored"],
            checked["now"]["share"],
            before,
        )
        assert [(row[0], row[1], float(row[2]), row[3] and float(row[3])) for row in viewed] == [expected]
        assert viewed[0][4] is not checked["healthy"]
        seen.append(viewed[0][4])

    assert seen == [False, False, True, False]


def test_dashboard_files_are_what_the_script_writes_and_read_only_the_two_sources():
    """The JSON files in the repository are the output of the script, and no panel reads anywhere else.

    リポジトリの JSON のファイルは、スクリプトの出力そのもの。どの panel も、2つの読み先のほかは読まない。
    """
    assert build_dashboards.stale() == []
    sources, panels = set(), 0
    for name in build_dashboards.BOARDS:
        board = json.loads((build_dashboards.OUT / name).read_text(encoding="utf-8"))
        assert board["editable"] is False and board["uid"].startswith("riskcopilot-")
        places = [(item["gridPos"]["x"], item["gridPos"]["y"]) for item in board["panels"]]
        assert len(set(places)) == len(places) and all(
            x + item["gridPos"]["w"] <= 24 for (x, _), item in zip(places, board["panels"], strict=True)
        )
        for item in board["panels"]:
            panels += 1
            sources |= {target["datasource"]["uid"] for target in item["targets"]}
    assert sources == {"riskcopilot-postgres", "riskcopilot-prometheus"} and panels >= 30


def run_as_dashboard(reader, query: str) -> list:
    """Run a panel's or a rule's SQL as Grafana would, with its macros filled in for the demo data's months.

    panel や rule の SQL を、Grafana と同じように実行する。マクロは、デモ用のデータの月で埋める。
    """
    query = re.sub(r"\$__timeFilter\(([a-z_.]+)\)", r"\1 BETWEEN '2026-10-01' AND '2027-01-31'", query)
    query = re.sub(r"\$__timeGroup\(([a-z_.]+), '[0-9a-z]+'\)", r"date_trunc('hour', \1)", query)
    assert "$__" not in query, query
    try:
        return reader.execute(query.replace("%", "%%")).fetchall()
    finally:
        reader.rollback()


def test_every_dashboard_query_runs_as_the_reader_role_and_reads_only_the_metrics_views(reader):
    """Each SQL panel of both dashboards answers for the role Grafana logs in with; the risk panels have rows.

    2つのダッシュボードの SQL の panel はどれも、Grafana がログインする役割で答えが返る。
    リスクの panel には行がある。
    """
    queries = build_dashboards.queries()
    empty = []
    for board, title, query in queries:
        assert "metrics." in query and not re.search(r"\b(public|vault|simulator)\.", query), title
        if not run_as_dashboard(reader, query) and board == "risk.json":
            empty.append(title)

    assert len(queries) >= 20
    # Nothing was closed in this data, so the panels about closed cases have nothing to show:
    # the cases closed a day, and the precision line of the model's quality.
    # このデータでは何も閉じていないので、閉じたケースの panel には、見せるものがない:
    # 日ごとの閉じたケースと、モデルの品質の precision の線。
    assert empty == ["Cases closed a day, by outcome", "Model quality, by week"]


def test_alert_rules_ask_the_metrics_views_and_known_series_for_one_number_each(reader):
    """Four rules. Each SQL rule returns one number for the reader role; the other names series that exist.

    rule は4つ。SQL の rule は、読む役割に対して数字を1つ返す。もう1つは、実在する系列の名前を使う。
    """
    path = Path(__file__).parents[2] / "ops" / "grafana" / "provisioning" / "alerting" / "rules.yml"
    rules = yaml.safe_load(path.read_text(encoding="utf-8"))["groups"][0]["rules"]
    exposed = {family.name for family in metrics.REGISTRY.collect()}
    asked = []
    for rule in rules:
        query = rule["data"][0]
        assert rule["condition"] == "C" and rule["data"][1]["model"]["type"] == "threshold"
        assert rule["noDataState"] == "OK" and rule["annotations"]["summary"]
        if query["datasourceUid"] == "riskcopilot-postgres":
            rows = run_as_dashboard(reader, query["model"]["rawSql"])
            assert len(rows) == 1 and isinstance(rows[0][0], float)
            asked.append("sql")
        else:
            assert query["datasourceUid"] == "riskcopilot-prometheus"
            named = set(re.findall(r"riskcopilot_[a-z_]+", query["model"]["expr"]))
            assert named and all(name.removesuffix("_bucket") in exposed for name in named)
            asked.append("prometheus")

    assert sorted(asked) == ["prometheus", "sql", "sql", "sql"] and len({rule["uid"] for rule in rules}) == 4


# --- the console's Overview / コンソールの Overview ---


def analyst(loaded) -> str:
    """An analyst for the length of a test (the caller rolls back). / テストのあいだだけのアナリスト。"""
    loaded.execute(
        "INSERT INTO users (user_id, display_name) VALUES ('u-analyst-1', 'A') ON CONFLICT DO NOTHING"
    )
    loaded.execute(
        "INSERT INTO user_roles (user_id, role, granted_by) VALUES ('u-analyst-1', 'analyst', 'test') "
        "ON CONFLICT DO NOTHING"
    )
    return "u-analyst-1"


def test_overview_counts_the_period_from_the_views_and_open_work_as_it_stands(loaded, database):
    """Alerts, closed cases and decided disputes are those of the period; open cases and deadlines are as now.

    Each number is compared with a count made directly on the tables.

    alert、閉じたケース、決着した dispute は、その期間のもの。開いているケースと期限は、いまの時点のもの。

    どの数字も、表を直接数えた結果と比べる。
    """
    try:
        user = analyst(loaded)
        newest = loaded.execute("SELECT max(raised_at) FROM alerts").fetchone()[0]
        now = newest + timedelta(hours=1)
        closing = loaded.execute(
            "SELECT case_id, alerts FROM cases ORDER BY alerts DESC, case_id LIMIT 2"
        ).fetchall()
        for (case_id, _), outcome in zip(closing, ("fraud", "false_alarm"), strict=True):
            loaded.execute("UPDATE cases SET assigned_to = %s WHERE case_id = %s", (user, case_id))
            loaded.execute("SELECT closed FROM close_case(%s, %s, %s, %s)", (user, case_id, outcome, now))
        found = risk_overview(loaded, Access(database["app"]), user, now, 7)
        week = (now - timedelta(days=7), now)
        raised = loaded.execute(
            "SELECT count(*), count(*) FILTER (WHERE band = 'high') FROM alerts "
            "WHERE raised_at BETWEEN %s AND %s",
            week,
        ).fetchone()
        still_open = loaded.execute("SELECT count(*) FROM cases WHERE status = 'open'").fetchone()[0]
        decided = loaded.execute(
            "SELECT count(*) FILTER (WHERE status = 'won'), count(*) FILTER (WHERE status = 'lost') "
            "FROM disputes WHERE received_at BETWEEN %s AND %s",
            week,
        ).fetchone()
        queue = work_queue(loaded, now)
        with pytest.raises(ValueError, match="period"):
            risk_overview(loaded, Access(database["app"]), user, now, 45)
    finally:
        loaded.rollback()

    alerts, cases, disputes = found["alerts"], found["cases"], found["disputes"]
    assert (alerts["total"], alerts["high"]) == raised and alerts["total"] > 50
    assert sum(day["high"] + day["review"] for day in alerts["by_day"]) == alerts["total"]
    assert alerts["by_reason"] and all(row["code"] != "M_TRANSACTION_TYPE" for row in alerts["by_reason"])
    assert found["false_positives"] == {
        "closed_alerts": closing[0][1] + closing[1][1],
        "fraud_alerts": closing[0][1],
        "false_alarms": closing[1][1],
        "rate": round(closing[1][1] / (closing[0][1] + closing[1][1]), 4),
    }
    assert cases["open"] == still_open == sum(row["cases"] for row in cases["by_age"])
    assert cases["closed"] == {"fraud": 1, "false_alarm": 1} and cases["median_hours_to_close"] is not None
    assert (disputes["won"], disputes["lost"]) == decided
    assert disputes["overdue"] + disputes["due_soon"] + disputes["later"] == len(queue) > 0
    assert found["release"]["healthy"] is True and found["days"] == 7 and PERIODS == (7, 30, 90)


def test_a_case_closed_as_fraud_sets_payments_apart_and_every_number_counts_each_alert(loaded, database):
    """Closed as fraud with two payments set apart: each alert has its own outcome, and the numbers follow.

    A payment of another case, every payment of the case, and payments set apart in a false alarm
    are refused and change nothing. Then the overview's judged alerts and the model's weeks count
    the two payments as false alarms, while the case itself counts as one case closed as fraud.

    2件の支払いを分けて、不正として閉じる: alert はそれぞれ自分の outcome を持ち、数字はそれに従う。

    ほかのケースの支払い、ケースの支払い全部、誤検知のケースで分けた支払いは、断られ、何も変わらない。
    そのあと、Overview の判定済みの alert と、モデルの週ごとの数字は、その2件を誤検知として数える。
    ケース自体は、不正として閉じたケース1件として数える。
    """
    close = "SELECT closed, why FROM close_case(%s, %s, %s, %s, %s)"
    try:
        user = analyst(loaded)
        now = loaded.execute("SELECT max(raised_at) FROM alerts").fetchone()[0] + timedelta(hours=1)
        case_id = loaded.execute(
            "SELECT case_id FROM cases WHERE status = 'open' ORDER BY alerts DESC, case_id LIMIT 1"
        ).fetchone()[0]
        payments = [
            row[0]
            for row in loaded.execute(
                "SELECT txn_id FROM alerts WHERE case_id = %s ORDER BY alert_id", (case_id,)
            )
        ]
        elsewhere = loaded.execute(
            "SELECT txn_id FROM alerts WHERE case_id <> %s ORDER BY alert_id LIMIT 1", (case_id,)
        ).fetchone()[0]
        loaded.execute("UPDATE cases SET assigned_to = %s WHERE case_id = %s", (user, case_id))

        refused = [
            loaded.execute(close, (user, case_id, "fraud", now, [elsewhere])).fetchone(),
            loaded.execute(close, (user, case_id, "fraud", now, payments)).fetchone(),
            loaded.execute(close, (user, case_id, "false_alarm", now, payments[:1])).fetchone(),
        ]
        still_open = loaded.execute(
            "SELECT c.status, count(a.outcome) FROM cases c JOIN alerts a USING (case_id) "
            "WHERE c.case_id = %s GROUP BY 1",
            (case_id,),
        ).fetchone()
        done = loaded.execute(close, (user, case_id, "fraud", now, payments[:2])).fetchone()
        stored = dict(loaded.execute("SELECT txn_id, outcome FROM alerts WHERE case_id = %s", (case_id,)))
        detail = loaded.execute(
            "SELECT detail FROM audit_log WHERE action = 'case_closed' AND resource = %s",
            (f"case:{case_id}",),
        ).fetchone()[0]
        found = risk_overview(loaded, Access(database["app"]), user, now, 7)
        weeks = loaded.execute(
            "SELECT sum(judged_alerts), sum(fraud_alerts) FROM metrics.model_quality_by_week"
        ).fetchone()
    finally:
        loaded.rollback()

    assert len(payments) >= 3
    assert [closed for closed, _ in refused] == [False, False, False]
    assert [why.split(":")[0].split(" ")[0] for _, why in refused] == ["A", "No", "Payments"]
    assert still_open == ("open", 0)
    assert done == (True, "")
    assert stored == {txn: "false_alarm" if txn in payments[:2] else "fraud" for txn in payments}
    assert detail == {"outcome": "fraud", "alerts": len(payments), "not_fraud": 2}
    assert found["false_positives"] == {
        "closed_alerts": len(payments),
        "fraud_alerts": len(payments) - 2,
        "false_alarms": 2,
        "rate": round(2 / len(payments), 4),
    }
    assert found["cases"]["closed"] == {"fraud": 1, "false_alarm": 0}
    assert weeks == (len(payments), len(payments) - 2)


def test_overview_and_the_grafana_panels_give_the_same_numbers_for_the_same_days(loaded, database):
    """One definition: the console's alerts and win rate equal what the dashboard's own queries return.

    定義は1つ: コンソールの alert の件数と勝率は、ダッシュボードのクエリが返す値と同じ。
    """
    try:
        user = analyst(loaded)
        now = loaded.execute("SELECT max(raised_at) FROM alerts").fetchone()[0] + timedelta(hours=1)
        found = risk_overview(loaded, Access(database["app"]), user, now, 30)
        window = f"BETWEEN '{(now - timedelta(days=30)).isoformat()}' AND '{now.isoformat()}'"
        panels = {}
        for board, title, query in build_dashboards.queries():
            if board == "risk.json" and title in ("Alerts", "Win rate"):
                query = re.sub(r"\$__timeFilter\(([a-z_.]+)\)", rf"\1 {window}", query)
                panels[title] = loaded.execute(query.replace("%", "%%")).fetchone()[0]
    finally:
        loaded.rollback()

    assert panels["Alerts"] == found["alerts"]["total"]
    assert float(panels["Win rate"]) == round(found["disputes"]["win_rate"] * 100, 1)
