"""Shared by the API tests: the application on the test database, and people who are logged in.

API のテストで共有するもの: テスト用のデータベースにつないだアプリと、ログインした人たち。
"""

from dataclasses import dataclass

import pytest
from fastapi.testclient import TestClient

from riskcopilot.access import sessions
from riskcopilot.access.users import DEMO_USERS, create_user
from riskcopilot.api.main import create_app
from riskcopilot.api.routes import CONSOLE_HEADER
from riskcopilot.api.services import Services
from riskcopilot.config import Settings
from riskcopilot.llm.fake import FakeLlm
from riskcopilot.llm.gateway import LlmGateway
from riskcopilot.retrieval.search import Retriever
from tests.access.conftest import ADMIN, World, audit_of, world  # noqa: F401
from tests.conftest import VAULT_KEY

PASSWORD = "correct-horse-battery-staple"  # noqa: S105 - a test value
LOCKED_OUT = "u-test-locked"
HEADERS = {"X-Requested-With": CONSOLE_HEADER}


@dataclass
class Site:
    """The application under test and what the tests need around it.

    テスト対象のアプリと、テストがその周りで必要とするもの。
    """

    world: World
    services: Services

    def visitor(self, **options) -> TestClient:
        """A browser that is not logged in. / ログインしていないブラウザ。"""
        return TestClient(create_app(self.services), headers=HEADERS, **options)

    def login(self, user_id: str, **options) -> TestClient:
        """A browser logged in as a person. / ある人としてログインしたブラウザ。"""
        browser = self.visitor(**options)
        answer = browser.post("/api/login", json={"user_id": user_id, "password": PASSWORD})
        assert answer.status_code == 200, answer.text
        return browser


@pytest.fixture(scope="module")
def site(world, database, tmp_path_factory):  # noqa: F811
    """The API on the loaded test database; every demo user can log in with the test password.

    Search is keyword-only, the model is the stand-in, and a "name" is any text with the word Rahul.

    取り込み済みのテスト用データベースにつないだ API。
    見本の利用者は、全員、テスト用のパスワードでログインできる。
    検索はキーワードだけ、モデルは代役、「氏名」は Rahul という語を含む文章とする。
    """
    create_user(world.app, world.access, ADMIN, LOCKED_OUT, "Person who forgets the password")
    world.app.commit()
    people = [user_id for user_id, *_ in DEMO_USERS] + [LOCKED_OUT, "u-test-merchant-a", "u-test-merchant-b"]
    for user_id in people:
        sessions.set_password(world.owner, user_id, PASSWORD)
    world.owner.commit()
    now = world.owner.execute("SELECT max(occurred_at) FROM transactions").fetchone()[0]
    services = Services(
        Settings().model_copy(
            update={"app_now": now, "app_env": "ci", "upload_inbox_dir": tmp_path_factory.mktemp("inbox")}
        ),
        database["app"],
        retriever=Retriever(None, None),
        gateway=LlmGateway(FakeLlm(), "fake"),
        finds_names=lambda text: "Rahul" in text,
    )
    services.__dict__["vault_key"] = VAULT_KEY
    yield Site(world, services)
    services.close()


@pytest.fixture(autouse=True)
def tidy(site):
    """After each test, remove the sessions and the actions it created (audit rows stay).

    テストごとに、そのテストが作ったセッションと操作を消す（監査ログの行は残る）。
    """
    yield
    owner = site.world.owner
    site.world.app.rollback()
    owner.rollback()
    owner.execute("SET session_replication_role = replica")
    owner.execute(
        "TRUNCATE sessions, simulator.operations, case_events, action_approvals, actions, evidence_uploads, "
        "dispute_steps"
    )
    owner.execute("SET session_replication_role = DEFAULT")
    owner.commit()
