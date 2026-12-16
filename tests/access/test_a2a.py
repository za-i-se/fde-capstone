"""Agent to agent: the fraud side tells the dispute agent, over A2A, that a case was closed as fraud.

Both services run here for real (the dispute agent through a test client); only the network
between them is replaced. What is checked: the card is signed and a changed card is not trusted,
the agent answers only with the token and believes only the database, a closed case and its
message exist together, nothing personal travels, a message sent twice changes nothing, and a
fraud dispute is then not contested.

エージェント同士: 不正の側が dispute のエージェントに、A2A で、ケースが不正として閉じられたと伝える。

ここでは、どちらのサービスも本物を動かす（dispute のエージェントは、テスト用のクライアントを通す）。
置き換えるのは、そのあいだのネットワークだけ。確かめること: カードには署名があり、変えたカードは
信用しない。エージェントは token があるときだけ答え、データベースの言うことだけを信じる。閉じたケースと、
そのメッセージは一緒にある。個人のものは運ばない。2回送っても何も変わらない。不正の dispute には、
そのあと反論しない。
"""

import base64
import json
import re
import urllib.error
import uuid
from datetime import UTC, datetime

import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat
from fastapi.testclient import TestClient
from pydantic import BaseModel, SecretStr

from riskcopilot.access import notes
from riskcopilot.agents import outbox
from riskcopilot.agents.card import card_for, sign, verified
from riskcopilot.agents.dispute_agent import create_app
from riskcopilot.agents.findings import findings_of
from riskcopilot.config import Settings
from riskcopilot.disputes.drafting import NOT_CONTESTED, draft_representment
from riskcopilot.llm.fake import FakeLlm
from riskcopilot.llm.gateway import LlmGateway
from riskcopilot.protection.text import remaining_shapes
from riskcopilot.retrieval.search import Retriever
from tests.access.conftest import ANALYST_1

AGENT = "http://dispute-agent"
TOKEN = "a2a-test-token-0123456789"  # noqa: S105 - a test value
NOW = datetime(2026, 12, 2, tzinfo=UTC)


def keys() -> tuple[str, str]:
    """A fresh Ed25519 key pair in URL-safe base64: (private, public). / 新しい鍵の組。"""
    private = Ed25519PrivateKey.generate()
    raw = private.private_bytes_raw()
    public = private.public_key().public_bytes(Encoding.Raw, PublicFormat.Raw)
    return base64.urlsafe_b64encode(raw).decode(), base64.urlsafe_b64encode(public).decode()


PRIVATE, PUBLIC = keys()
SETTINGS = Settings(
    _env_file=None,
    dispute_agent_url=AGENT,
    a2a_token=SecretStr(TOKEN),
    a2a_signing_key=SecretStr(PRIVATE),
    a2a_card_public_key=PUBLIC,
)


@pytest.fixture
def model():
    """The model the dispute agent assesses with; a test may change how it answers.

    dispute のエージェントが判断に使うモデル。テストで答え方を変えられる。
    """
    return FakeLlm(fail_with=RuntimeError("no model in this test"))


@pytest.fixture
def agent(db, model):
    """The dispute agent on the test database, and the two functions the sender talks to it with.

    テスト用のデータベースにつないだ dispute のエージェントと、送る係がそれと話す2つの関数。
    """
    app = create_app(
        SETTINGS, conninfo=db.conninfo, gateway=LlmGateway(model, "fake"), retriever=Retriever(None, None)
    )
    client = TestClient(app)

    def get(url: str) -> dict:
        """GET through the test client. / テスト用のクライアントで GET。"""
        return client.get(url.removeprefix(AGENT)).json()

    def post(url: str, token: str, body: dict) -> dict:
        """POST through the test client with the token. / token を付けて、テスト用のクライアントで POST。"""
        answer = client.post(url.removeprefix(AGENT), json=body, headers={"Authorization": f"Bearer {token}"})
        return answer.json()

    return client, get, post


@pytest.fixture
def fraud_case(db):
    """An open case, assigned to an analyst, whose customer has an open dispute of a fraud reason.

    Out: (case ID, the fraud dispute's ID).

    アナリストが担当する、開いているケース。その顧客には、不正を理由にした、開いている dispute がある。
    出力:（ケースの ID、不正の dispute の ID）。
    """
    found = db.owner.execute(
        "SELECT c.case_id, d.dispute_id FROM disputes d "
        "JOIN reason_codes r ON r.network = d.network AND r.reason_code = d.reason_code "
        "JOIN transactions t ON t.txn_id = d.txn_id JOIN cases c ON c.customer_ref = t.customer_ref "
        "WHERE d.status = 'open' AND c.status = 'open' AND r.category = 'fraud_unauthorised' "
        "ORDER BY c.case_id LIMIT 1"
    ).fetchone()
    assert found, "the test dataset has an open case beside an open fraud dispute"
    db.owner.execute("UPDATE cases SET assigned_to = %s WHERE case_id = %s", (ANALYST_1, found[0]))
    db.owner.commit()
    return found


def test_the_agent_card_is_signed_and_a_changed_card_is_not_trusted():
    """The served card checks out with the public key; another address, a removed skill or another key do not.

    出すカードは、公開鍵で確かめられる。別の住所、skill を消したもの、別の鍵は、通らない。
    """
    card = sign(card_for(AGENT), PRIVATE)
    moved = card | {"url": "http://somewhere-else/a2a"}
    no_skill = card | {"skills": []}
    _, other_public = keys()

    assert verified(card, PUBLIC, f"{AGENT}/a2a")
    assert not verified(moved, PUBLIC, "http://somewhere-else/a2a")
    assert not verified(no_skill, PUBLIC, f"{AGENT}/a2a")
    assert not verified(card, other_public, f"{AGENT}/a2a")
    assert not verified(
        {key: value for key, value in card.items() if key != "signatures"}, PUBLIC, f"{AGENT}/a2a"
    )


def test_the_agent_answers_only_with_the_token_and_only_what_it_offers(agent, audit_of):
    """No token is 401 and recorded; another method and another skill are JSON-RPC errors.

    token がなければ 401 で、記録する。ほかのメソッド、ほかの skill は、JSON-RPC のエラー。
    """
    client, _, post = agent
    message = {
        "role": "user",
        "messageId": str(uuid.uuid4()),
        "parts": [{"kind": "data", "data": {"skill": "x"}}],
    }
    body = {"jsonrpc": "2.0", "id": 1, "method": "message/send", "params": {"message": message}}

    without = client.post("/a2a", json=body)
    wrong = client.post("/a2a", json=body, headers={"Authorization": "Bearer not-the-token"})
    other_method = post(f"{AGENT}/a2a", TOKEN, body | {"method": "tasks/cancel"})
    other_skill = post(f"{AGENT}/a2a", TOKEN, body)

    assert (without.status_code, wrong.status_code) == (401, 401)
    assert [row[1] for row in audit_of("unknown", "a2a_request")[-2:]] == ["denied", "denied"]
    assert other_method["error"]["code"] == -32601
    assert other_skill["error"]["code"] == -32602


def test_a_case_closed_as_fraud_reaches_the_dispute_agent_and_its_fraud_dispute_is_not_contested(
    db, agent, fraud_case, audit_of
):
    """Closing the case writes the message; the sender delivers it; the agent records it once; no letter.

    The message holds IDs and a time only. Sent again, it records nothing new. Drafting the fraud
    dispute afterwards asks no model and answers "not contested".

    ケースを閉じるとメッセージが書かれ、送る係が届け、エージェントが1回だけ記録する。反論文は作らない。
    メッセージは ID と時刻だけ。もう一度送っても、新しく記録するものはない。そのあと不正の dispute を
    下書きしても、モデルには尋ねず、「反論しない」と答える。
    """
    case_id, dispute_id = fraud_case
    _, get, post = agent
    notes.close_case(db.app, db.access, ANALYST_1, case_id, "fraud", NOW)
    db.app.commit()
    task_id, payload = db.app.execute(
        "SELECT task_id, payload FROM a2a_outbox WHERE case_id = %s AND status = 'pending'", (case_id,)
    ).fetchone()
    db.app.commit()

    sent = outbox.deliver(db.app, SETTINGS, get=get, post=post)
    status, result = db.app.execute(
        "SELECT status, result FROM a2a_outbox WHERE task_id = %s", (task_id,)
    ).fetchone()
    findings = db.app.execute(
        "SELECT dispute_id, advice, stated_by FROM dispute_findings WHERE case_id = %s", (case_id,)
    ).fetchall()
    again = post(f"{AGENT}/a2a", TOKEN, {
        "jsonrpc": "2.0", "id": 2, "method": "message/send",
        "params": {"message": {
            "role": "user", "messageId": str(task_id), "parts": [{"kind": "data", "data": payload}],
        }},
    })  # fmt: skip
    model = FakeLlm()
    drafted = draft_representment(db.app, dispute_id, LlmGateway(model, "fake"), Retriever(None, None))
    db.app.rollback()

    assert set(payload) == {"skill", "case_id", "transactions", "confirmed_by", "confirmed_at"}
    assert payload["case_id"] == case_id and payload["confirmed_by"] == ANALYST_1
    assert not remaining_shapes(json.dumps(payload))
    assert sent == {"completed": 1, "failed": 0, "pending": 0} and status == "completed"
    assert (dispute_id, "do_not_contest", ANALYST_1) in findings
    assert {item["dispute_id"] for item in result["disputes"]} == {row[0] for row in findings}
    assert again["result"]["status"]["state"] == "completed"
    assert not any(item["new"] for item in again["result"]["artifacts"][0]["parts"][0]["data"]["disputes"])
    assert drafted.status == NOT_CONTESTED and f"case {case_id}" in drafted.message and model.asked == []
    assert audit_of("dispute-agent", "fraud_finding_recorded")[-1][2] == f"dispute:{dispute_id}"


def test_a_card_that_does_not_check_out_or_an_agent_that_is_away_keeps_the_message_and_gives_up_later(
    db, agent
):
    """A tampered card sends nothing; an agent that does not answer is tried again; ten failures end it.

    書き換えたカードには、何も送らない。答えないエージェントには、送り直す。10 回失敗したら、終わりにする。
    """
    client, get, post = agent
    case_id = db.owner.execute("SELECT case_id FROM cases ORDER BY case_id LIMIT 1").fetchone()[0]
    task_id = outbox.enqueue(db.app, case_id, ANALYST_1, NOW)
    db.app.commit()
    calls = []

    def tampered(url: str) -> dict:
        """The real card with another address. / 住所を変えた、本物のカード。"""
        return get(url) | {"url": "http://elsewhere/a2a"}

    def away(url: str) -> dict:
        """An agent that does not answer. / 答えないエージェント。"""
        raise urllib.error.URLError("connection refused")

    def counting(url: str, token: str, body: dict) -> dict:
        """A sender that only counts. / 数えるだけの送り先。"""
        calls.append(body)
        return post(url, token, body)

    first = outbox.deliver(db.app, SETTINGS, get=tampered, post=counting)
    second = outbox.deliver(db.app, SETTINGS, get=away, post=counting)
    for _ in range(outbox.MAX_ATTEMPTS):
        outbox.deliver(db.app, SETTINGS, get=away, post=counting)
    status, attempts, why = db.app.execute(
        "SELECT status, attempts, last_error FROM a2a_outbox WHERE task_id = %s", (task_id,)
    ).fetchone()
    db.app.commit()

    assert first["pending"] == second["pending"] == 1 and calls == []
    assert (status, attempts) == ("failed", outbox.MAX_ATTEMPTS)
    assert why == "The dispute agent did not answer."


def test_a_message_for_a_case_not_closed_as_fraud_fails_and_records_nothing(db, agent):
    """The agent believes the database, not the message: an open case gives a failed task and no finding.

    エージェントは、メッセージではなくデータベースを信じる: 開いているケースなら、Task は失敗し、記録はない。
    """
    _, _, post = agent
    case_id, txn_id = db.owner.execute(
        "SELECT c.case_id, t.txn_id FROM cases c JOIN transactions t USING (customer_ref) "
        "WHERE c.status = 'open' ORDER BY c.case_id DESC LIMIT 1"
    ).fetchone()
    data = {
        "skill": "fraud_confirmed", "case_id": case_id, "transactions": [txn_id],
        "confirmed_by": ANALYST_1, "confirmed_at": NOW.isoformat(),
    }  # fmt: skip
    message = {"role": "user", "messageId": str(uuid.uuid4()), "parts": [{"kind": "data", "data": data}]}

    answer = post(
        f"{AGENT}/a2a",
        TOKEN,
        {"jsonrpc": "2.0", "id": 3, "method": "message/send", "params": {"message": message}},
    )
    recorded = db.owner.execute(
        "SELECT count(*) FROM dispute_findings WHERE case_id = %s", (case_id,)
    ).fetchone()[0]
    db.owner.rollback()

    assert answer["result"]["status"]["state"] == "failed"
    assert "not closed as fraud" in answer["result"]["status"]["message"]["parts"][0]["text"]
    assert recorded == 0


def supported_and_invented(instructions: str, content: str, shape: type[BaseModel]) -> BaseModel:
    """A model that writes one claim its source supports and one with a number nobody wrote.

    出典が支える主張を1つと、誰も書いていない数を含む主張を1つ書くモデル。
    """
    record = re.search(r'<document id="(fraud-case:\d+)"[^>]*>\n(.*?)</document>', content, re.S)
    payment = re.search(r"- (\S+) on ", record.group(2)).group(1)
    return shape.model_validate({
        "claims": [
            {
                "text": f"Payment {payment} is one of the payments confirmed as fraud.",
                "sources": [record.group(1)],
            },
            {"text": "The merchant refunded 98765.43 INR already.", "sources": [record.group(1)]},
        ],
        "suggestion": "accept",
    })  # fmt: skip


@pytest.fixture
def mixed_case(db):
    """An open case, assigned to an analyst, whose customer has an open dispute whose reason is not fraud.

    Out: (case ID, that dispute's ID).

    アナリストが担当する、開いているケース。その顧客には、理由が不正ではない、開いている dispute がある。
    出力:（ケースの ID、その dispute の ID）。
    """
    found = db.owner.execute(
        "SELECT c.case_id, d.dispute_id FROM disputes d "
        "JOIN reason_codes r ON r.network = d.network AND r.reason_code = d.reason_code "
        "JOIN transactions t ON t.txn_id = d.txn_id JOIN cases c ON c.customer_ref = t.customer_ref "
        "WHERE d.status = 'open' AND c.status = 'open' AND r.category <> 'fraud_unauthorised' "
        "ORDER BY c.case_id LIMIT 1"
    ).fetchone()
    assert found, "the test dataset has an open case beside an open dispute that is not about fraud"
    db.owner.execute("UPDATE cases SET assigned_to = %s WHERE case_id = %s", (ANALYST_1, found[0]))
    db.owner.commit()
    return found


def close_and_deliver(db, agent, case_id: int) -> dict:
    """Close the case as fraud and let the sender deliver it. Out: the round's counts.

    ケースを不正として閉じ、送る係に届けさせる。出力: その回の数。
    """
    _, get, post = agent
    notes.close_case(db.app, db.access, ANALYST_1, case_id, "fraud", NOW)
    db.app.commit()
    return outbox.deliver(db.app, SETTINGS, get=get, post=post)


def test_the_agent_writes_its_own_judgement_with_the_model_and_keeps_only_what_its_sources_support(
    db, agent, model, mixed_case, audit_of
):
    """After answering, the agent asks the model about the dispute that is not about fraud.

    The model receives our record of the fraud case beside the dispute's documents; of its two
    claims, the one its source supports is kept and the invented number is dropped; the
    suggestion is stored and shown with the finding; the dispute's status is unchanged.

    答えたあとで、エージェントは、不正ではない dispute についてモデルに尋ねる。
    モデルは dispute の文書と並べて、不正の case の記録を受け取る。2つの主張のうち、出典が支えるものは残り、
    作った数は落ちる。提案は保存され、finding と一緒に出る。dispute の状態は変わらない。
    """
    case_id, dispute_id = mixed_case
    model.fail_with, model.reply = None, supported_and_invented
    sent = close_and_deliver(db, agent, case_id)
    found = findings_of(db.app, dispute_id)
    status = db.app.execute("SELECT status FROM disputes WHERE dispute_id = %s", (dispute_id,)).fetchone()[0]
    db.app.commit()
    prompt = next(content for _, content in model.asked if f'id="fraud-case:{case_id}"' in content)

    assert sent["completed"] == 1
    assert found[0]["advice"] == "note"
    judged = found[0]["assessment"]
    assert judged["status"] == "assessed" and judged["suggestion"] == "accept"
    assert [claim["sources"] for claim in judged["claims"]] == [[f"fraud-case:{case_id}"]]
    assert judged["dropped"] == 1 and "98765" not in json.dumps(judged)
    assert "Closed by: " + ANALYST_1 in prompt and not remaining_shapes(prompt)
    assert status == "open"
    assert f"dispute:{dispute_id}" in [row[2] for row in audit_of("dispute-agent", "fraud_finding_assessed")]


def test_without_a_model_the_finding_says_why_and_the_fraud_side_is_answered_all_the_same(
    db, agent, mixed_case
):
    """The model fails: the task is still completed and the finding records why there is no judgement.

    モデルが失敗しても、Task は完了し、finding には判断がない理由が残る。
    """
    case_id, dispute_id = mixed_case
    sent = close_and_deliver(db, agent, case_id)
    judged = findings_of(db.app, dispute_id)[0]["assessment"]
    db.app.commit()

    assert sent["completed"] == 1
    assert judged["status"] == "not_assessed" and judged["reason"]
