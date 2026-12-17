"""Fixtures shared by all tests: the small generated dataset and a real PostgreSQL test database.

The dataset is generated once per test run from stand-ins, so no download is needed.

Each test run gets a database and an application role of its own, created at the start and
dropped at the end, so the tests never touch the data of the development database.

すべてのテストが共通で使う準備（fixture）: 小さい生成データセットと、
本物の PostgreSQL のテスト用データベース。

データセットは、テストの実行ごとに1回、代用データから生成する。ダウンロードは要らない。

テストの実行ごとに、専用のデータベースとアプリ用の役割を最初に作り、最後に消す。
開発用のデータベースのデータには、テストは一切触れない。
"""

import contextlib
import json
import os
import secrets

import pandas as pd
import psycopg
import pytest
from psycopg import sql
from psycopg.conninfo import make_conninfo

from datagen.build import generate, write
from datagen.config import GenConfig
from datagen.paysim import synthetic_base
from riskcopilot.config import Settings
from riskcopilot.db.connection import owner_conninfo
from riskcopilot.db.migrate import migrate

# Which gate of the release pipeline a test belongs to. One place decides it, by where the test
# is and what it is called, so that no test is left outside every gate.
#   security    protection of data, access control, the leak tests of every exit, prompt injection
#   quality     the measured thresholds a release must reach
#   functional  everything else (the default: no marker)
# テストが、リリースのパイプラインのどのゲートに属するか。テストの場所と名前から、1か所で決める。
# どのゲートにも入らないテストを作らないため。
#   security    データの保護、アクセス制御、すべての出口の漏えいテスト、prompt injection
#   quality     リリースが達していなければならない、測ったしきい値
#   functional  それ以外すべて（既定。印なし）
TEST_TOPIC_PREFIXES = ("test.", "test-")
SECURITY_PATHS = (
    "tests/protection/",
    "tests/access/",
    "tests/console/",
    "tests/test_log_safety.py",
    "tests/test_tracing.py",
    "tests/api/test_tracing_api.py",
    "tests/llm/test_untrusted.py",
)
SECURITY_WORDS = (
    "planted", "leak", "injection", "card_number", "refus", "denied", "negative", "unmask", "protection",
    "goes_to_the_model",
)  # fmt: skip
QUALITY_PATHS = ("tests/quality/", "tests/training/")


def pytest_collection_modifyitems(items):
    """Mark every collected test with its gate (see above). / 集めたテストに、属するゲートの印を付ける。"""
    for item in items:
        path, name = item.nodeid.split("::")[0], item.name.lower()
        if path.startswith(QUALITY_PATHS):
            item.add_marker(pytest.mark.quality)
        elif path.startswith(SECURITY_PATHS) or any(word in name for word in SECURITY_WORDS):
            item.add_marker(pytest.mark.security)


@pytest.fixture(scope="session")
def out(tmp_path_factory):
    """Generate the small dataset once for the whole test run and return its folder.

    It uses the stand-ins for PaySim and Loghub, so no downloaded file is needed.

    小さいデータセットをテスト全体で1回だけ生成し、そのフォルダを返す。

    PaySim と Loghub は代用データを使うので、ダウンロードしたファイルは要らない。
    """
    cfg = GenConfig.small()
    folder = tmp_path_factory.mktemp("generated")
    write(generate(cfg, synthetic_base(cfg.n_transactions * 2, cfg.seed)), cfg, folder, "synthetic-base")
    return folder


@pytest.fixture(scope="session")
def batch(out):
    """The batch CSV as a frame of strings (empty cells stay empty strings).

    バッチの CSV を、文字列の表として読む（空のセルは空文字のまま）。
    """
    return pd.read_csv(out / "transactions.csv", dtype=str, keep_default_na=False)


@pytest.fixture(scope="session")
def stream(out):
    """The stream file as a list of JSON events.

    ストリームのファイルを、JSON イベントのリストとして読む。
    """
    return [json.loads(line) for line in (out / "transactions_stream.jsonl").read_text().splitlines()]


@pytest.fixture(scope="session")
def labels(out):
    """The ground-truth labels as a frame of strings.

    正解ラベルを、文字列の表として読む。
    """
    return pd.read_csv(out / "labels" / "transactions_labels.csv", dtype=str, keep_default_na=False)


TABLES = [
    "source_files", "dispute_steps", "dispute_findings", "a2a_outbox", "chat_messages", "conversations",
    "sessions",
    "simulator.operations",
    "case_events", "action_approvals",
    "actions", "case_notes", "user_roles", "users", "audit_log", "drafts", "llm_calls", "chunks",
    "ring_transactions", "ring_members", "ring_links", "rings", "alerts", "scores", "cases",
    "security_events", "rejected_records", "ingestion_runs", "token_masks", "documents", "log_events",
    "disputes", "transactions", "reason_codes", "merchants", "vault.entries",
]  # fmt: skip
TOKEN_KEY = b"test-token-key-0123456789abcdef-0123456789"
VAULT_KEY = bytes(range(32))


def empty_all_tables(conn: psycopg.Connection) -> None:
    """Empty every table of the test database and commit.

    The audit log refuses TRUNCATE by a trigger. Only a superuser can switch triggers off for a
    session, which is what happens here, in a throwaway database.

    テスト用のデータベースの表を、すべて空にして確定する。

    監査ログは、trigger で TRUNCATE を断る。trigger をセッションの間だけ止められるのは、スーパーユーザーだけ。
    ここでは、使い捨てのデータベースに対して、それを行っている。
    """
    conn.execute("SET session_replication_role = replica")
    conn.execute("TRUNCATE " + ", ".join(TABLES) + " RESTART IDENTITY CASCADE")
    conn.execute("SET session_replication_role = DEFAULT")
    conn.commit()


@pytest.fixture(scope="session")
def database():
    """A freshly migrated test database. Out: the two connection strings and the application role.

    Without a reachable PostgreSQL the tests are skipped, unless REQUIRE_DB=1 (set in CI), where a
    missing database is a failure.

    表を作ったばかりのテスト用のデータベース。出力: 2つの接続の文字列と、アプリ用の役割。

    PostgreSQL につながらないときは、テストを飛ばす。ただし REQUIRE_DB=1（CI で設定する）のときは、
    データベースがないことを失敗として扱う。
    """
    settings = Settings()
    try:
        admin = psycopg.connect(owner_conninfo(settings), autocommit=True, connect_timeout=3)
    except (RuntimeError, psycopg.OperationalError):
        if os.environ.get("REQUIRE_DB") == "1":
            raise
        pytest.skip("PostgreSQL is not reachable (start it with `make up`)")
    suffix = secrets.token_hex(4)
    name, role, password = f"rc_test_{suffix}", f"rc_test_app_{suffix}", secrets.token_urlsafe(16)
    admin.execute(sql.SQL("CREATE DATABASE {}").format(sql.Identifier(name)))
    owner = make_conninfo(owner_conninfo(settings), dbname=name)
    migrate(owner, role, password)
    app = make_conninfo(owner, user=role, password=password)
    yield {"owner": owner, "app": app, "app_role": role, "app_password": password}
    admin.execute(sql.SQL("DROP DATABASE {} WITH (FORCE)").format(sql.Identifier(name)))
    admin.execute(sql.SQL("DROP ROLE {}").format(sql.Identifier(role)))
    admin.close()


@pytest.fixture
def connection(database):
    """An owner-role connection to the test database, with every table emptied first.

    テスト用のデータベースへの、持ち主の役割の接続。先にすべての表を空にする。
    """
    with psycopg.connect(database["owner"]) as conn:
        empty_all_tables(conn)
        yield conn


@pytest.fixture
def app_connection(database):
    """A connection to the test database as the application role (worker and API).

    テスト用のデータベースへの、アプリ用の役割（ワーカーと API）の接続。
    """
    with psycopg.connect(database["app"]) as conn:
        yield conn


@pytest.fixture
def bootstrap():
    """The address of a reachable Kafka-protocol broker, or skip (fail when REQUIRE_STREAM=1, as in CI).

    つながる Kafka プロトコルのブローカーのアドレス。つながらなければ飛ばす
    （CI のように REQUIRE_STREAM=1 なら、失敗にする）。

    The topics a test made on the broker (names that begin with "test." or "test-") are deleted after it.

    テストがブローカーに作ったトピック（名前が "test." か "test-" で始まるもの）は、テストのあとで消す。
    """
    from confluent_kafka.admin import AdminClient

    address = Settings().kafka_bootstrap
    admin = AdminClient({"bootstrap.servers": address, "log_level": 0})
    try:
        before = set(admin.list_topics(timeout=5).topics)
    except Exception:
        if os.environ.get("REQUIRE_STREAM") == "1":
            raise
        pytest.skip("no broker reachable (start it with `make stream`)")
    yield address
    # A test's own topics are removed afterwards. Left behind, a few dozen a run, they filled the
    # disk of the local broker until it stopped (2026-12-14).
    # テストが作ったトピックは、あとで消す。残しておくと、1回の実行で数十個ずつたまり、手元のブローカーの
    # ディスクを埋めて、ブローカーが止まった（2026-12-14）。
    made = [
        topic
        for topic in admin.list_topics(timeout=5).topics
        if topic not in before and topic.startswith(TEST_TOPIC_PREFIXES)
    ]
    if made:
        for removal in admin.delete_topics(made, operation_timeout=10).values():
            with contextlib.suppress(Exception):
                removal.result(15)


@pytest.fixture(scope="session")
def wipe():
    """The function that empties every table, for fixtures that load their own data.

    すべての表を空にする関数。自分でデータを入れるフィクスチャのためのもの。
    """
    return empty_all_tables


@pytest.fixture(scope="module")
def loaded(database, out, wipe):
    """The small dataset ingested and scored once for a test module. Tests only read it, or roll back.

    小さいデータセットを、テストのモジュールごとに1回、取り込んで採点する。テストは読むだけか、取り消す。
    """
    from riskcopilot.correlation.store import correlate
    from riskcopilot.ingestion.runner import SOURCES, ingest_source
    from riskcopilot.protection import Tokenizer
    from riskcopilot.scoring.history import rebuild_state
    from riskcopilot.scoring.model import LinearModel
    from riskcopilot.scoring.scorer import Scorer
    from riskcopilot.stream import TRANSACTIONS_TOPIC
    from riskcopilot.stream.memory import InMemoryBroker
    from riskcopilot.worker import GROUP, run

    with psycopg.connect(database["owner"]) as connection:
        wipe(connection)
        broker = InMemoryBroker()
        tokenizer = Tokenizer(TOKEN_KEY)
        for source in SOURCES:
            ingest_source(connection, source, out, tokenizer, VAULT_KEY, None, broker.producer())
        connection.commit()
        # The worker stores and scores the transactions that ingestion published.
        # 取り込みが出した取引を、ワーカーが保存して採点する。
        with psycopg.connect(database["app"]) as app:
            state, _ = rebuild_state(app)
            app.rollback()
            run(
                broker.consumer(TRANSACTIONS_TOPIC, GROUP),
                broker.producer(),
                app,
                until_idle=0,
                poll_seconds=0,
                scorer=Scorer(LinearModel.load(), state),
                after_alerts=correlate,
            )
        yield connection
