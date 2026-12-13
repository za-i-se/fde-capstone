"""Shared by the dispute tests: the small dataset, ingested and scored once per test module.

異議のテストで共有するもの: 小さいデータセット。テストのモジュールごとに1回、取り込んで採点する。
"""

import psycopg
import pytest

from riskcopilot.correlation.store import correlate
from riskcopilot.ingestion.runner import SOURCES, ingest_source
from riskcopilot.protection import Tokenizer
from riskcopilot.scoring.history import rebuild_state
from riskcopilot.scoring.model import LinearModel
from riskcopilot.scoring.scorer import Scorer
from riskcopilot.stream import TRANSACTIONS_TOPIC
from riskcopilot.stream.memory import InMemoryBroker
from riskcopilot.worker import GROUP, run

TOKEN_KEY = b"test-token-key-0123456789abcdef-0123456789"
VAULT_KEY = bytes(range(32))
TABLES = (
    "drafts, llm_calls, chunks, ring_transactions, ring_members, ring_links, rings, alerts, scores, cases, "
    "security_events, rejected_records, ingestion_runs, token_masks, documents, log_events, disputes, "
    "transactions, reason_codes, merchants, vault.entries"
)


@pytest.fixture(scope="module")
def loaded(database, out):
    """The small dataset ingested once for this module: everything except the name model. Read-only tests.

    このモジュールのために、小さいデータセットを1回だけ取り込む（氏名のモデルは使わない）。
    テストは読むだけ。
    """
    with psycopg.connect(database["owner"]) as connection:
        connection.execute(f"TRUNCATE {TABLES} RESTART IDENTITY CASCADE")
        connection.commit()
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
