"""Cases: every alert belongs to one case, and a customer has at most one open case.

ケース: すべてのアラートは1つのケースに属し、顧客が持つ開いているケースは多くても1つ。
"""

from datetime import UTC, datetime, timedelta

import psycopg
import pytest

from riskcopilot.access.control import Access
from riskcopilot.correlation.cases import add_alert_to_case
from riskcopilot.ingestion.runner import SOURCES, ingest_source
from riskcopilot.protection import Tokenizer
from riskcopilot.scoring.history import rebuild_state
from riskcopilot.scoring.model import LinearModel
from riskcopilot.scoring.rescore import rescore, rescore_release
from riskcopilot.scoring.scorer import Scorer
from riskcopilot.stream import TRANSACTIONS_TOPIC
from riskcopilot.stream.memory import InMemoryBroker
from riskcopilot.worker import GROUP, run
from training.simulated_outcomes import fraud_transactions, simulate

TOKEN_KEY = b"test-token-key-0123456789abcdef-0123456789"
VAULT_KEY = bytes(range(32))
NEEDED = {"merchants", "device_gateway_logs", "transactions_csv", "transactions_stream"}
START = datetime(2026, 11, 10, 12, 0, tzinfo=UTC)


@pytest.fixture
def broker(connection, out):
    """A broker holding every transaction of the small dataset; the gateway log is in the database.

    小さいデータセットの取引がすべて入ったブローカー。ゲートウェイのログは、データベースに入っている。
    """
    broker = InMemoryBroker()
    tokenizer = Tokenizer(TOKEN_KEY)
    for source in SOURCES:
        if source.name in NEEDED:
            ingest_source(connection, source, out, tokenizer, VAULT_KEY, None, broker.producer())
    return broker


def close(connection, case_id, outcome="false_alarm"):
    """Close a case as its assignee would, through the database's function; make the analyst if needed.

    担当者がするのと同じく、データベースの関数でケースを閉じる。アナリストがいなければ作る。
    """
    connection.execute(
        "INSERT INTO users (user_id, display_name) VALUES ('u-analyst-1', 'Analyst') ON CONFLICT DO NOTHING"
    )
    connection.execute("UPDATE cases SET assigned_to = 'u-analyst-1' WHERE case_id = %s", (case_id,))
    closed = connection.execute(
        "SELECT closed, why FROM close_case('u-analyst-1', %s, %s, %s)", (case_id, outcome, START)
    ).fetchone()
    assert closed == (True, "")


def work(database, broker):
    """Run a freshly started scoring worker until the topic is empty; return its report.

    起動したばかりの採点つきのワーカーを、トピックが空になるまで動かし、その結果を返す。
    """
    with psycopg.connect(database["app"]) as app:
        state, _ = rebuild_state(app)
        app.rollback()
        scorer = Scorer(LinearModel.load(), state)
        return run(
            broker.consumer(TRANSACTIONS_TOPIC, GROUP),
            broker.producer(),
            app,
            until_idle=0,
            batch=200,
            # These tests count commits by messages; the time limit of a commit has tests of its own.
            # ここのテストは、確定をメッセージの数で数える。確定の時間の上限には、専用のテストがある。
            max_wait=None,
            poll_seconds=0,
            scorer=scorer,
        )


def case_table(connection) -> list[tuple]:
    """Every case as (customer, status, alerts, max score), in a fixed order.

    すべてのケースを（顧客、状態、アラートの数、いちばん高いスコア）として、決まった順番で返す。
    """
    return connection.execute(
        "SELECT customer_ref, status, alerts, max_score FROM cases ORDER BY customer_ref"
    ).fetchall()


def test_first_alert_opens_a_case_and_later_ones_join_it(connection):
    """Three alerts of one customer make one case; another customer gets a case of their own.

    1人の顧客のアラート3件は、1つのケースになる。別の顧客には、別のケースができる。
    """
    first = add_alert_to_case(connection, "CUST-00000001", START, 0.4)
    second = add_alert_to_case(connection, "CUST-00000001", START + timedelta(hours=2), 0.95)
    third = add_alert_to_case(connection, "CUST-00000001", START + timedelta(hours=1), 0.2)
    other = add_alert_to_case(connection, "CUST-00000002", START, 0.5)
    case = connection.execute(
        "SELECT alerts, max_score, opened_at, last_alert_at FROM cases WHERE case_id = %s", (first,)
    ).fetchone()

    assert first == second == third != other
    assert case == (3, 0.95, START, START + timedelta(hours=2))


def test_database_refuses_a_second_open_case_for_a_customer(connection):
    """Even a plain INSERT cannot open a second case for a customer; after closing, a new one opens.

    ただの INSERT でも、同じ顧客に2つ目のケースは開けない。閉じたあとは、新しいケースが開く。
    """
    first = add_alert_to_case(connection, "CUST-00000001", START, 0.4)
    connection.commit()

    with pytest.raises(psycopg.errors.UniqueViolation):
        connection.execute(
            "INSERT INTO cases (customer_ref, opened_at, last_alert_at, alerts, max_score) "
            "VALUES ('CUST-00000001', now(), now(), 1, 0.5)"
        )
    connection.rollback()
    close(connection, first)
    reopened = add_alert_to_case(connection, "CUST-00000001", START + timedelta(days=3), 0.6)

    assert reopened != first
    assert connection.execute("SELECT count(*) FROM cases").fetchone() == (2,)


def test_every_alert_of_the_worker_is_in_exactly_one_case(connection, database, broker):
    """After the worker ran, the cases add up: one per alerted customer, holding all of their alerts.

    ワーカーが動いたあと、ケースの数が合う: アラートの出た顧客ごとに1つで、その顧客のアラートが全部入る。
    """
    report = work(database, broker)
    alerts, cases, in_cases, customers = connection.execute(
        "SELECT (SELECT count(*) FROM alerts), (SELECT count(*) FROM cases), "
        "(SELECT sum(alerts) FROM cases), "
        "(SELECT count(DISTINCT t.customer_ref) FROM alerts a JOIN transactions t USING (txn_id))"
    ).fetchone()
    wrong_customer = connection.execute(
        "SELECT count(*) FROM alerts a JOIN transactions t USING (txn_id) JOIN cases c USING (case_id) "
        "WHERE c.customer_ref <> t.customer_ref"
    ).fetchone()[0]
    open_per_customer = connection.execute(
        "SELECT max(n) FROM (SELECT count(*) n FROM cases WHERE status = 'open' GROUP BY customer_ref) x"
    ).fetchone()[0]

    assert report.alerts == alerts == in_cases > 0
    assert cases == customers < alerts
    assert wrong_customer == 0
    assert open_per_customer == 1


def test_replay_and_restart_do_not_change_the_cases(connection, database, broker):
    """Delivering every event again adds no case and no alert to a case (NFR-17).

    すべてのイベントをもう一度届けても、ケースは増えず、ケースの中のアラートも増えない（NFR-17）。
    """
    work(database, broker)
    before = case_table(connection)
    broker.committed.clear()

    report = work(database, broker)

    assert report.stored == 0
    assert case_table(connection) == before


def test_rescoring_rebuilds_the_same_cases(connection, database, broker):
    """Scoring everything again gives the same cases as the worker built alert by alert.

    すべてを採点し直すと、ワーカーがアラート1件ずつ作ったのと同じケースになる。
    """
    work(database, broker)
    before = case_table(connection)

    rescore(connection, LinearModel.load())

    assert case_table(connection) == before
    assert connection.execute("SELECT count(*) FROM alerts WHERE case_id IS NULL").fetchone() == (0,)


def test_rescoring_keeps_a_case_with_its_id_and_the_work_people_did_on_it(connection, database, broker):
    """After scoring again: same case ID, same assignee, same note; an empty case stays only if worked on.

    採点し直したあとも、ケースの ID、担当者、メモは同じ。
    アラートのなくなったケースは、人が作業したものだけ残る。
    """
    work(database, broker)
    case_id, customer = connection.execute(
        "SELECT case_id, customer_ref FROM cases ORDER BY case_id LIMIT 1"
    ).fetchone()
    connection.execute("INSERT INTO users (user_id, display_name) VALUES ('u-analyst-1', 'Fraud analyst 1')")
    connection.execute("UPDATE cases SET assigned_to = 'u-analyst-1' WHERE case_id = %s", (case_id,))
    connection.execute(
        "INSERT INTO case_notes (note_id, case_id, author, body) "
        "VALUES ('note:1', %s, 'u-analyst-1', 'Watch.')",
        (case_id,),
    )
    quiet = [
        connection.execute(
            "INSERT INTO cases (customer_ref, opened_at, last_alert_at, alerts, max_score, assigned_to) "
            "VALUES (%s, %s, %s, 1, 0.5, %s) RETURNING case_id",
            (customer_ref, START, START, assignee),
        ).fetchone()[0]
        for customer_ref, assignee in (("CUST-QUIET-WORKED", "u-analyst-1"), ("CUST-QUIET-UNTOUCHED", None))
    ]
    before = case_table(connection)

    rescore(connection, LinearModel.load())

    kept = connection.execute(
        "SELECT case_id, assigned_to, alerts > 0 FROM cases WHERE customer_ref = %s", (customer,)
    ).fetchone()
    assert kept == (case_id, "u-analyst-1", True)
    assert connection.execute("SELECT case_id FROM case_notes").fetchall() == [(case_id,)]
    assert connection.execute(
        "SELECT case_id, alerts FROM cases WHERE case_id = ANY(%s)", (quiet,)
    ).fetchall() == [(quiet[0], 0)]
    assert [row for row in case_table(connection) if not row[0].startswith("CUST-QUIET")] == [
        row for row in before if not row[0].startswith("CUST-QUIET")
    ]


def test_worker_role_cannot_close_or_delete_a_case(app_connection, connection):
    """The worker's role opens cases and adds alerts; closing and deleting are not its to do.

    ワーカーの役割は、ケースを開き、アラートを足す。閉じることと消すことは、できない。
    """
    add_alert_to_case(app_connection, "CUST-00000001", START, 0.4)
    add_alert_to_case(app_connection, "CUST-00000001", START, 0.6)
    app_connection.commit()

    for statement in (
        "UPDATE cases SET status = 'closed'",
        "DELETE FROM cases",
        "UPDATE cases SET customer_ref = 'x'",
    ):
        with pytest.raises(psycopg.errors.InsufficientPrivilege):
            app_connection.execute(statement)
        app_connection.rollback()
    assert connection.execute("SELECT alerts FROM cases").fetchone() == (2,)


def test_family_tokens_reach_the_stored_transactions(connection, database, broker, out):
    """Stored transactions carry the three family tokens, and no clear value comes with them.

    保存された取引には3つの系列トークンが入っていて、平文の値は一緒に入ってこない。
    """
    import json

    work(database, broker)
    row = connection.execute(
        "SELECT count(*), count(device_family_token), count(email_stem_token), count(phone_block_token) "
        "FROM transactions"
    ).fetchone()
    prefixes = connection.execute(
        "SELECT DISTINCT left(device_family_token, 4), left(email_stem_token, 4), left(phone_block_token, 4) "
        "FROM transactions WHERE email_stem_token IS NOT NULL"
    ).fetchall()
    stored = "\n".join(r[0] for r in connection.execute("SELECT t::text FROM transactions t"))
    canaries = [c["value"] for c in json.loads((out / "canaries.json").read_text())]

    assert row[0] == row[1] > 1000
    assert row[2] > 0.9 * row[0]
    assert row[3] > 0.9 * row[0]
    assert prefixes == [("DVF_", "EMS_", "PHB_")]
    assert [value for value in canaries if value in stored] == []


def everything_scored(connection) -> dict:
    """The scores, the alerts and the cases, each in a fixed order, without the IDs the database gives.

    スコア、アラート、ケースを、それぞれ決まった順番で返す。データベースが振る ID は含めない。
    """
    return {
        "scores": connection.execute(
            "SELECT txn_id, band, round(score::numeric, 6), reason_codes, model_version, rules_version "
            "FROM scores ORDER BY txn_id"
        ).fetchall(),
        "alerts": connection.execute(
            "SELECT a.txn_id, a.band, c.customer_ref FROM alerts a JOIN cases c USING (case_id) "
            "ORDER BY a.txn_id"
        ).fetchall(),
        "cases": connection.execute(
            "SELECT customer_ref, status, alerts, round(max_score::numeric, 6), opened_at, last_alert_at "
            "FROM cases ORDER BY customer_ref"
        ).fetchall(),
    }


def a_bad_release_scores(connection) -> tuple[int, int]:
    """Make the newest 1,500 scores those of another rules version that raised an alert on every third.

    Out: how many false alerts it raised and how many of them opened a case of their own.

    新しいほうから 1,500 件のスコアを、別のルールの版が採点したものに変える。その版は、3件に1件を
    アラートにした。

    出力: 出した誤ったアラートの数と、そのうち新しくケースを開いた数。
    """
    newest = connection.execute(
        "SELECT s.txn_id, s.band, t.customer_ref, t.occurred_at "
        "FROM scores s JOIN transactions t USING (txn_id) "
        "ORDER BY t.occurred_at DESC, t.txn_id DESC LIMIT 1500"
    ).fetchall()
    connection.execute(
        "UPDATE scores SET rules_version = 'rules-bad' WHERE txn_id = ANY(%s)", ([row[0] for row in newest],)
    )
    cases_before = connection.execute("SELECT count(*) FROM cases").fetchone()[0]
    quiet = [row for row in newest if row[1] == "none"][::3]
    for txn_id, _, customer_ref, occurred_at in quiet:
        connection.execute(
            "UPDATE scores SET band = 'high', score = 0.95, reason_codes = '{R_REPEAT_AMOUNT}' "
            "WHERE txn_id = %s",
            (txn_id,),
        )
        case_id = add_alert_to_case(connection, customer_ref, occurred_at, 0.95)
        connection.execute(
            "INSERT INTO alerts (txn_id, score, band, reason_codes, raised_at, case_id) "
            "VALUES (%s, 0.95, 'high', '{R_REPEAT_AMOUNT}', %s, %s)",
            (txn_id, occurred_at, case_id),
        )
    return len(quiet), connection.execute("SELECT count(*) FROM cases").fetchone()[0] - cases_before


def test_what_one_release_scored_is_computed_again_and_everything_else_is_left_as_it_was(
    connection, database, broker
):
    """After a bad release, the scores, alerts and cases are again those the good release gives.

    The bad release's false alerts are gone, the cases they alone opened are gone, and the cases
    that were there before have their old counts and times: the table equals the one from before.

    悪いリリースのあと、スコア・アラート・ケースが、正常なリリースが出すものに戻る。

    悪いリリースの誤ったアラートは消え、それだけで開いたケースも消え、前からあったケースは、件数も時刻も元に戻る:
    表は、悪いリリースの前と同じになる。
    """
    work(database, broker)
    good = everything_scored(connection)
    model = LinearModel.load()
    false_alerts, new_cases = a_bad_release_scores(connection)
    assert false_alerts > 300 and new_cases > 100 and everything_scored(connection) != good

    report = rescore_release(connection, model, model.version, "rules-bad")

    assert everything_scored(connection) == good
    assert report["transactions"] == 1500 and report["alerts_removed"] >= false_alerts
    assert report["cases_removed"] == new_cases
    assert connection.execute("SELECT count(*) FROM scores WHERE rules_version = 'rules-bad'").fetchone() == (
        0,
    )


def test_case_of_a_false_alert_stays_when_a_person_has_worked_on_it(connection, database, broker):
    """A case that only the bad release's alert opened is kept, without alerts, once it has an assignee.

    悪いリリースのアラートだけで開いたケースでも、担当者が付いていれば、アラート 0 件のまま残す。
    """
    work(database, broker)
    model = LinearModel.load()
    customers_before = {row[0] for row in connection.execute("SELECT customer_ref FROM cases")}
    a_bad_release_scores(connection)
    worked_on = connection.execute(
        "SELECT case_id FROM cases WHERE NOT customer_ref = ANY(%s) ORDER BY case_id LIMIT 1",
        (list(customers_before),),
    ).fetchone()[0]
    connection.execute("INSERT INTO users (user_id, display_name) VALUES ('u-analyst-1', 'Analyst 1')")
    connection.execute("UPDATE cases SET assigned_to = 'u-analyst-1' WHERE case_id = %s", (worked_on,))

    rescore_release(connection, model, model.version, "rules-bad")

    kept = connection.execute(
        "SELECT alerts, assigned_to FROM cases WHERE case_id = %s", (worked_on,)
    ).fetchone()
    assert kept == (0, "u-analyst-1")
    assert {row[0] for row in connection.execute("SELECT customer_ref FROM cases WHERE alerts > 0")} <= (
        customers_before
    )


def test_scoring_again_keeps_the_alerts_and_scores_a_person_has_judged(connection, database, broker):
    """A closed case keeps its alerts, their scores and its numbers through a full rescore and a release's.

    Everything else is computed anew, and the customer of the closed case gets no second case from it.

    閉じたケースは、すべてを採点し直しても、あるリリースの分だけを採点し直しても、アラート・そのスコア・件数を保つ。

    それ以外は、計算し直される。閉じたケースの顧客に、やり直しのせいで2つ目のケースが開くことはない。
    """
    work(database, broker)
    case_id, customer, held = connection.execute(
        "SELECT case_id, customer_ref, alerts FROM cases ORDER BY alerts DESC, case_id LIMIT 1"
    ).fetchone()
    close(connection, case_id, "fraud")
    connection.execute(
        "UPDATE scores SET rules_version = 'rules-bad' "
        "WHERE txn_id IN (SELECT txn_id FROM alerts WHERE case_id = %s)",
        (case_id,),
    )
    connection.commit()

    def judged():
        """The closed case's alerts with their scores, and its own numbers. / 閉じたケースの中身。"""
        rows = connection.execute(
            "SELECT a.alert_id, a.txn_id, a.score, a.status, s.scored_at, s.rules_version FROM alerts a "
            "JOIN scores s USING (txn_id) WHERE a.case_id = %s ORDER BY a.alert_id",
            (case_id,),
        ).fetchall()
        case = connection.execute(
            "SELECT status, outcome, alerts, max_score FROM cases WHERE case_id = %s", (case_id,)
        ).fetchone()
        return rows, case

    before = judged()
    others_before = connection.execute(
        "SELECT count(*) FROM alerts WHERE case_id <> %s", (case_id,)
    ).fetchone()[0]
    model = LinearModel.load()
    release = rescore_release(connection, model, model.version, "rules-bad")
    after_release = judged()
    everything = rescore(connection, model)
    after_everything = judged()

    assert len(before[0]) == held > 0 and before[1][:3] == ("closed", "fraud", held)
    assert after_release == before and after_everything == before
    assert (release["judged_kept"], release["transactions"], release["alerts_removed"]) == (held, 0, 0)
    assert everything["judged_kept"] == held and everything["alerts"] == others_before
    assert connection.execute(
        "SELECT count(*) FROM cases WHERE customer_ref = %s", (customer,)
    ).fetchone() == (1,)
    assert (
        connection.execute("SELECT count(*) FROM scores").fetchone()[0] == everything["transactions"] + held
    )


def test_simulated_analysts_close_the_oldest_cases_and_decide_from_the_ground_truth(
    connection, database, broker, out
):
    """Three, then up to five, then nothing more: oldest first, by simulated users, outcomes as labelled.

    Every close went through the audit log, and no case is closed before its last alert or after "now".

    3件、次に合計 5 件まで、そのあとは何もしない: 古い順に、模擬の利用者が閉じ、outcome は正解ラベルのとおり。

    閉じたことは、すべて監査ログに残る。最後のアラートより前や、「いま」より後に閉じたケースはない。
    """
    work(database, broker)
    truth = fraud_transactions(out / "labels" / "transactions_labels.csv")
    now = connection.execute("SELECT max(last_alert_at) FROM cases").fetchone()[0] + timedelta(hours=1)
    connection.commit()

    with psycopg.connect(database["app"]) as app:
        access = Access(database["app"])
        runs = [simulate(app, access, truth, target, now) for target in (3, 5, 5)]
        audited = app.execute(
            "SELECT count(*) FROM audit_log WHERE action = 'case_closed' AND outcome = 'done' "
            "AND actor LIKE 'u-sim-analyst-%'"
        ).fetchone()[0]
    closed = connection.execute(
        "SELECT c.outcome, c.closed_by, c.closed_at BETWEEN c.last_alert_at AND %s, c.opened_at, c.alerts, "
        "(SELECT array_agg(a.txn_id) FROM alerts a WHERE a.case_id = c.case_id AND a.status = 'closed') "
        "FROM cases c WHERE c.status = 'closed' ORDER BY c.opened_at, c.case_id",
        (now,),
    ).fetchall()
    oldest_open = connection.execute("SELECT min(opened_at) FROM cases WHERE status = 'open'").fetchone()[0]
    in_false_alarms = sum(row[4] for row in closed if row[0] == "false_alarm")

    assert [(run["closed_before"], run["closed_now"]) for run in runs] == [(0, 3), (3, 2), (5, 0)]
    assert len(closed) == audited == 5 and closed[-1][3] <= oldest_open
    assert {row[1] for row in closed} == {"u-sim-analyst-1", "u-sim-analyst-2", "u-sim-analyst-3"}
    assert all(row[2] and len(row[5]) == row[4] for row in closed)
    assert [row[0] for row in closed] == [
        "fraud" if any(truth[txn_id] for txn_id in row[5]) else "false_alarm" for row in closed
    ]
    assert runs[-1]["alerts_closed"] == sum(row[4] for row in closed)
    assert runs[-1]["false_positive_rate"] == round(in_false_alarms / runs[-1]["alerts_closed"], 4)
