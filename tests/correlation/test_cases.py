"""Cases: every alert belongs to one case, and a customer has at most one open case.

ケース: すべてのアラートは1つのケースに属し、顧客が持つ開いているケースは多くても1つ。
"""

from datetime import UTC, datetime, timedelta

import psycopg
import pytest

from riskcopilot.correlation.cases import add_alert_to_case
from riskcopilot.ingestion.runner import SOURCES, ingest_source
from riskcopilot.protection import Tokenizer
from riskcopilot.scoring.history import rebuild_state
from riskcopilot.scoring.model import LinearModel
from riskcopilot.scoring.rescore import rescore
from riskcopilot.scoring.scorer import Scorer
from riskcopilot.stream import TRANSACTIONS_TOPIC
from riskcopilot.stream.memory import InMemoryBroker
from riskcopilot.worker import GROUP, run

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
    connection.execute("UPDATE cases SET status = 'closed' WHERE case_id = %s", (first,))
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
