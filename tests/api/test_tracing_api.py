"""Traces of API requests: the chat with its model call, and the steps of an action (OBS-01, MD-07).

API のリクエストのトレース: チャットとそのモデルの呼び出し、操作の手順（OBS-01、MD-07）。
"""

import json

import pytest
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter

from riskcopilot import tracing
from riskcopilot.config import Settings

ANALYST_1, APPROVER_1 = "u-analyst-1", "u-approver1-1"


@pytest.fixture
def spans():
    """Tracing switched on with an exporter that keeps the spans in memory. Out: the exporter.

    スパンをメモリに取っておく exporter で、トレースを有効にする。出力: その exporter。
    """
    exporter = InMemorySpanExporter()
    tracing.configure(Settings(_env_file=None), "api", exporter)
    yield exporter
    tracing.shutdown()


def test_a_chat_request_is_one_trace_with_the_model_call_inside_and_no_text(site, spans):
    """Request, copilot and model call are one trace; the answer carries its ID; no text of the chat is in it.

    リクエスト、コパイロット、モデルの呼び出しが、1本のトレースになる。答えに、その ID が付く。
    質問や答えの文面は、トレースに入らない。
    """
    browser = site.login(ANALYST_1)
    spans.clear()
    question = "What is known about merchant M-20431 and the customer Rahul?"

    answer = browser.post("/api/chat", json={"message": question})

    assert answer.status_code == 200
    exported = {span.name: span for span in spans.get_finished_spans()}
    request, copilot, model = exported["POST /api/chat"], exported["copilot.answer"], exported["llm.call"]
    assert answer.headers["X-Trace-Id"] == f"{request.context.trace_id:032x}"
    assert copilot.parent.span_id == request.context.span_id
    assert model.parent.span_id == copilot.context.span_id
    assert request.attributes["user.id"] == ANALYST_1 and request.attributes["http.status"] == 200
    assert copilot.attributes["copilot.status"] == "answered" and copilot.attributes["prompt.version"]
    assert model.attributes["openinference.span.kind"] == "LLM" and model.attributes["llm.outcome"] == "ok"
    assert model.attributes["llm.token_count.prompt"] > 0
    everything = json.dumps([[s.name, dict(s.attributes)] for s in exported.values()])
    assert "Rahul" not in everything and "What is known" not in everything


def test_the_steps_of_one_action_can_be_found_by_its_id_across_people(site, spans):
    """Proposal, approval and execution are requests of different people; every span names the action.

    A route is traced by its pattern, so the ID of a record is an attribute and never part of a name.

    提案・承認・実行は、別々の人のリクエスト。どのスパンにも、操作の ID が入る。
    ルートは、その型で追う。記録の ID は属性に入り、名前には入らない。
    """
    analyst, approver = site.login(ANALYST_1), site.login(APPROVER_1)
    spans.clear()
    proposal = {"action_type": "payout_hold", "target": site.world.merchant_a, "reason": "Refunds rose"}
    proposal["case_id"] = site.world.case_id

    action_id = analyst.post("/api/actions", json=proposal).json()["action_id"]
    approver.post(f"/api/actions/{action_id}/approve", json={})
    analyst.post(f"/api/actions/{action_id}/run")

    exported = spans.get_finished_spans()
    steps = [s for s in exported if s.attributes.get("action.id") == action_id]
    assert [s.attributes["action.step"] for s in steps] == ["propose", "approve", "execute"]
    assert [s.attributes["action.status"] for s in steps] == ["proposed", "approved", "verified"]
    assert steps[0].attributes["case.id"] == site.world.case_id
    assert len({s.context.trace_id for s in steps}) == 3
    names = {s.name for s in exported}
    assert "POST /api/actions/{action_id}/approve" in names and not [
        name for name in names if action_id in name
    ]
    by_id = {s.context.span_id: s for s in exported}
    assert {by_id[s.parent.span_id].attributes["user.id"] for s in steps} == {ANALYST_1, APPROVER_1}


def test_a_refused_request_and_a_request_nobody_is_logged_in_for_are_traced_too(site, spans):
    """A refusal is a span with its status; an unknown address is traced without a route name of its own.

    断りは、状態つきのスパンになる。知らないアドレスは、固有のルート名なしで追う。
    """
    spans.clear()
    assert site.visitor().get("/api/cases").status_code == 401
    assert site.login(ANALYST_1).get("/api/audit").status_code == 403
    assert site.visitor().get("/api/nothing/4001317634757180").status_code == 404

    exported = spans.get_finished_spans()
    statuses = {s.name: s.attributes["http.status"] for s in exported if "http.status" in s.attributes}
    assert statuses["GET /api/cases"] == 401 and statuses["GET /api/audit"] == 403
    assert statuses["GET unmatched"] == 404
    assert "4001317634757180" not in json.dumps([[s.name, dict(s.attributes)] for s in exported])
