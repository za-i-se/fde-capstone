"""Shared by the access-control tests: the loaded dataset with people, two merchants and a case.

アクセス制御のテストで共有するもの: 取り込んだデータセットと、登場人物、2つの加盟店、ケース1件。
"""

from dataclasses import dataclass

import psycopg
import pytest

from riskcopilot.access.control import Access
from riskcopilot.access.roles import MERCHANT_USER
from riskcopilot.access.users import create_user, grant_role, seed_demo_users
from riskcopilot.retrieval.indexer import sync_chunks

ADMIN = "u-admin-1"
SUPPORT = "u-support-1"
ANALYST_1 = "u-analyst-1"
ANALYST_2 = "u-analyst-2"
ANALYST_3 = "u-analyst-3"
APPROVER_1 = "u-approver1-1"
APPROVER_2 = "u-approver2-1"
COMPLIANCE = "u-compliance-1"
MERCHANT_A_USER = "u-test-merchant-a"
MERCHANT_B_USER = "u-test-merchant-b"


@dataclass
class World:
    """What the tests act on: connections, the access check, and IDs taken from the loaded data.

    テストが相手にするもの: 接続、権限の検査、取り込んだデータから取った ID。
    """

    owner: psycopg.Connection
    app: psycopg.Connection
    conninfo: str
    access: Access
    merchant_a: str
    merchant_b: str
    dispute_a: str
    dispute_b: str
    txn_b: str
    case_id: int
    name_token: str
    email_token: str
    card_token: str
    address_token: str


@pytest.fixture(scope="module")
def world(loaded, database):
    """The loaded dataset, chunked, with the demo users and one user for each of two merchants.

    取り込んだデータセット。チャンクに切ってあり、見本の利用者と、2つの加盟店それぞれの利用者がいる。
    """
    owner = loaded
    sync_chunks(owner)
    (merchant_a, dispute_a), (merchant_b, dispute_b) = owner.execute(
        "SELECT merchant_id, min(dispute_id) FROM disputes GROUP BY merchant_id ORDER BY merchant_id LIMIT 2"
    ).fetchall()
    txn_b = owner.execute(
        "SELECT min(txn_id) FROM transactions WHERE merchant_id = %s", (merchant_b,)
    ).fetchone()[0]
    case_id, name_token, email_token = owner.execute(
        "SELECT c.case_id, t.name_token, t.email_token FROM cases c JOIN transactions t USING (customer_ref) "
        "WHERE t.name_token IS NOT NULL AND t.email_token IS NOT NULL ORDER BY c.case_id LIMIT 1"
    ).fetchone()
    card_token = owner.execute("SELECT min(card_token) FROM transactions").fetchone()[0]
    address_token = owner.execute("SELECT min(token) FROM vault.entries WHERE kind = 'ADR'").fetchone()[0]
    owner.commit()
    access = Access(database["app"])
    with psycopg.connect(database["app"]) as app:
        seed_demo_users(app)
        for user_id, merchant in ((MERCHANT_A_USER, merchant_a), (MERCHANT_B_USER, merchant_b)):
            create_user(app, access, ADMIN, user_id, f"User of {merchant}", merchant)
            grant_role(app, access, ADMIN, user_id, MERCHANT_USER)
        app.commit()
        yield World(
            owner, app, database["app"], access, merchant_a, merchant_b, dispute_a, dispute_b, txn_b, case_id,
            name_token, email_token, card_token, address_token,
        )  # fmt: skip


@pytest.fixture
def db(world):
    """The world; what a test wrote on either connection and did not commit is rolled back afterwards.

    テストの舞台。テストがどちらかの接続で書いて、確定しなかったものは、あとで取り消す。
    """
    yield world
    world.app.rollback()
    world.owner.rollback()


def audit_rows(world, actor, action=None):
    """Committed audit rows of one person as (action, outcome, resource, detail), oldest first.

    ある人の、確定済みの監査ログの行。（行為、結果、対象、詳細）を、古い順に返す。
    """
    with psycopg.connect(world.conninfo) as fresh:
        return fresh.execute(
            "SELECT action, outcome, resource, detail FROM audit_log WHERE actor = %s "
            "AND (%s::text IS NULL OR action = %s) ORDER BY entry_id",
            (actor, action, action),
        ).fetchall()


@pytest.fixture
def audit_of(world):
    """The function that reads a person's committed audit rows. / ある人の監査ログの行を読む関数。"""
    return lambda actor, action=None: audit_rows(world, actor, action)
