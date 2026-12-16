"""The dispute agent: a service of its own that speaks A2A (JSON-RPC 2.0 over HTTP).

    make dispute-agent   # uvicorn riskcopilot.agents.dispute_agent:create_app --factory --port 8010

    GET  /.well-known/agent-card.json   the signed Agent Card
    POST /a2a                           "message/send" with a data part of the skill "fraud_confirmed";
                                        the answer is a Task, completed with an artifact, or failed

A caller must send the shared token (Bearer). A request without it is 401 and is recorded. The
agent connects to the database as the application role: it reads cases and disputes and writes
its findings and audit rows, nothing else.

dispute のエージェント: A2A（HTTP 上の JSON-RPC 2.0）を話す、独立したサービス。

呼ぶ側は、共有の token（Bearer）を送らなければならない。token のない依頼は 401 で、記録される。
エージェントは、アプリ用の役割でデータベースにつなぐ: ケースと dispute を読み、自分の記録と監査ログを書く。
それ以外はしない。
"""

import hmac
import uuid
from datetime import UTC, datetime

import psycopg
from fastapi import BackgroundTasks, FastAPI, Header, Request
from fastapi.responses import JSONResponse
from pydantic import ValidationError

from riskcopilot.access import audit
from riskcopilot.agents.assessment import MAX_PER_MESSAGE, assess_all
from riskcopilot.agents.card import SKILL, card_for, sign
from riskcopilot.agents.findings import ACTOR, FraudConfirmed, NotConfirmed, record
from riskcopilot.config import Settings, get_settings
from riskcopilot.db.connection import app_conninfo
from riskcopilot.llm.gateway import LlmGateway
from riskcopilot.log_safety import install_log_redaction
from riskcopilot.retrieval.search import Retriever

INVALID_REQUEST, NO_METHOD, INVALID_PARAMS = -32600, -32601, -32602


def _error(request_id, code: int, message: str) -> JSONResponse:
    """A JSON-RPC error answer. / JSON-RPC のエラーの答え。"""
    return JSONResponse({"jsonrpc": "2.0", "id": request_id, "error": {"code": code, "message": message}})


def _task(task_id: str, context_id: str, state: str, data: dict | None = None, why: str = "") -> dict:
    """A Task as A2A answers it: its state and, when completed, one artifact with the data.

    A2A の答えとしての Task: 状態と、完了したときは、データを持つ artifact を1つ。
    """
    status = {"state": state, "timestamp": datetime.now(UTC).isoformat()}
    if why:
        status["message"] = {
            "role": "agent", "messageId": str(uuid.uuid4()), "parts": [{"kind": "text", "text": why}],
        }  # fmt: skip
    task = {"kind": "task", "id": task_id, "contextId": context_id, "status": status}
    if data is not None:
        task["artifacts"] = [
            {"artifactId": str(uuid.uuid4()), "name": "disputes", "parts": [{"kind": "data", "data": data}]}
        ]
    return task


def create_app(
    settings: Settings | None = None,
    conninfo: str | None = None,
    gateway: LlmGateway | None = None,
    retriever: Retriever | None = None,
) -> FastAPI:
    """The dispute agent's application. A function, so that every test gets its own.

    In: the settings and, for tests, the database to connect to as the application role, the
    model's gateway and the search. Without them, the agent builds its own from the settings the
    first time it assesses a finding (the same model and search as the API).

    dispute のエージェントのアプリ。テストごとに新しく作れるよう、関数にしてある。
    入力: 設定と、テストのために、アプリ用の役割でつなぐデータベース、モデルの gateway、検索。
    渡さなければ、最初に判断するときに、設定から自分で組み立てる（API と同じモデルと検索）。
    """
    settings = settings or get_settings()
    install_log_redaction()
    app = FastAPI(title="PaySentry dispute agent", docs_url=None, redoc_url=None, openapi_url=None)
    conninfo = conninfo or app_conninfo(settings)
    parts: dict = {"gateway": gateway, "retriever": retriever}

    def judge_in_background(case_id: int, dispute_ids: list[str]) -> None:
        """Assess the "note" findings after the answer has gone (ADR 0039).

        答えを返したあとに、"note" の finding を判断する（ADR 0039）。
        """
        if parts["gateway"] is None or parts["retriever"] is None:
            from riskcopilot.api.services import Services

            services = Services.from_settings(settings)
            parts["gateway"] = parts["gateway"] or services.llm
            parts["retriever"] = parts["retriever"] or services.search
        assess_all(conninfo, case_id, dispute_ids, parts["gateway"], parts["retriever"])

    base = settings.dispute_agent_url or "http://127.0.0.1:8010"

    @app.get("/.well-known/agent-card.json")
    def agent_card() -> dict:
        """The signed Agent Card. / 署名付きの Agent Card。"""
        if settings.a2a_signing_key is None:
            return JSONResponse({"error": "The agent has no signing key."}, status_code=503)
        return sign(card_for(base), settings.a2a_signing_key.get_secret_value())

    @app.post("/a2a")
    async def a2a(
        request: Request, background: BackgroundTasks, authorization: str | None = Header(default=None)
    ) -> JSONResponse:
        """Answer one JSON-RPC request. Only "message/send" with the skill "fraud_confirmed" is known.

        JSON-RPC の依頼に1つ答える。知っているのは、skill "fraud_confirmed" の "message/send" だけ。
        """
        token = settings.a2a_token.get_secret_value() if settings.a2a_token else None
        given = (authorization or "").removeprefix("Bearer ").strip()
        if not token or not hmac.compare_digest(given.encode(), token.encode()):
            audit.append_committed(conninfo, "unknown", "a2a_request", audit.DENIED, resource="a2a")
            return JSONResponse({"error": "A valid token is required."}, status_code=401)
        try:
            body = await request.json()
        except ValueError:
            return _error(None, INVALID_REQUEST, "The body is not JSON.")
        request_id = body.get("id") if isinstance(body, dict) else None
        if not isinstance(body, dict) or body.get("jsonrpc") != "2.0":
            return _error(request_id, INVALID_REQUEST, "Not a JSON-RPC 2.0 request.")
        if body.get("method") != "message/send":
            return _error(request_id, NO_METHOD, "Only message/send is offered.")
        message = (body.get("params") or {}).get("message") or {}
        parts = [part for part in message.get("parts", []) if part.get("kind") == "data"]
        data = parts[0].get("data", {}) if parts else {}
        if data.get("skill") != SKILL:
            return _error(request_id, INVALID_PARAMS, f"The data part must name the skill {SKILL}.")
        try:
            task_id = str(uuid.UUID(str(message.get("messageId"))))
            confirmed = FraudConfirmed.model_validate({k: v for k, v in data.items() if k != "skill"})
        except (ValueError, ValidationError):
            return _error(request_id, INVALID_PARAMS, "The message does not have the shape of the skill.")
        context_id = message.get("contextId") or f"case:{confirmed.case_id}"
        with psycopg.connect(conninfo) as connection:
            try:
                done = record(connection, confirmed, uuid.UUID(task_id))
            except NotConfirmed as refusal:
                connection.rollback()
                audit.append_committed(
                    conninfo, ACTOR, "a2a_task_failed", audit.DENIED, resource=f"case:{confirmed.case_id}",
                    detail={"why": str(refusal), "task_id": task_id},
                )  # fmt: skip
                return JSONResponse(
                    {
                        "jsonrpc": "2.0",
                        "id": request_id,
                        "result": _task(task_id, context_id, "failed", why=str(refusal)),
                    }
                )
            connection.commit()
        to_judge = [
            item["dispute_id"] for item in done["disputes"] if item["new"] and item["advice"] == "note"
        ]
        if to_judge:
            # The model is slow and may fail: it runs after the answer, so the fraud side never waits.
            # モデルは遅く、失敗もする: 答えのあとで動かすので、不正の担当は待たない。
            background.add_task(judge_in_background, confirmed.case_id, to_judge[:MAX_PER_MESSAGE])
        done["assessments_pending"] = to_judge[:MAX_PER_MESSAGE]
        return JSONResponse(
            {"jsonrpc": "2.0", "id": request_id, "result": _task(task_id, context_id, "completed", done)}
        )

    return app
