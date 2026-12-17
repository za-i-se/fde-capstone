"""The tools the copilot's model may call.

Eight of the nine only read. The ninth, `prepare_action`, prepares the draft of a proposal and
stores nothing. There is no tool that approves, rejects, executes or unmasks: whatever the model
is told, by a user or by a text it reads, it cannot do those things.

Every tool runs "as" the person who is chatting, through the same functions the console uses
(`access.views`, `Workflow`). So the model sees what that person may see, a refusal is recorded
like any other, and what comes back holds tokens and IDs. Text written by customers or merchants
(search hits) has instruction-like sentences taken out before the model reads it.

    lookup_transaction   one transaction with its risk score and reasons        (TOOL-01)
    device_history       who used a device, how often, declines, ring links     (TOOL-02)
    merchant_profile     activity, disputes, rings and the refund analysis      (TOOL-03, question 3)
    dispute_status       deadline and evidence of one dispute                   (TOOL-04, question 2)
    deadlines_at_risk    disputes overdue or due within 48 hours                (question 4)
    find_rings           the fraud rings with their evidence                    (question 1)
    search_knowledge     policies, complaints and evidence the person may read
    draft_representment  the cited draft of step 6c; the letter goes to the person, not the model
    prepare_action       the draft of a proposal for a privileged action        (question 5)

コパイロットのモデルが呼べる道具。

9つのうち8つは、読むだけ。9つ目の `prepare_action` は、提案の下書きを用意するだけで、何も保存しない。
承認・却下・実行・マスクの解除をする道具は、存在しない: モデルが、利用者や、読んだ文章から何を言われても、
それらは、できない。

どの道具も、チャットをしている人「として」動き、コンソールと同じ関数（`access.views`、`Workflow`）を通る。
だから、モデルに見えるのは、その人に見えるものだけ。断ったことは、ほかと同じく記録される。返ってくるものは、
トークンと ID。顧客や加盟店が書いた文章（検索結果）は、モデルが読む前に、指示らしい文を取り除く。
"""

import inspect
import json
from dataclasses import dataclass
from datetime import date, datetime

import psycopg

from riskcopilot import tracing
from riskcopilot.access import scoped, views
from riskcopilot.access.control import Access, AccessDenied
from riskcopilot.actions.workflow import Workflow
from riskcopilot.llm.client import ToolCall
from riskcopilot.llm.gateway import LlmGateway
from riskcopilot.llm.untrusted import neutralise
from riskcopilot.retrieval.search import Retriever

RINGS_SHOWN = 8
DISPUTES_SHOWN = 15
OVERDUE_SHOWN = 5
HIT_CHARACTERS = 700
_ACTIONS = ["payout_hold", "refund", "block_card", "block_account", "block_merchant", "representment"]


def _tool(name: str, description: str, **properties: dict) -> dict:
    """The description of one tool in the form the model's API takes (all arguments required).

    道具1つの説明を、モデルの API が受け取る形にする（引数は、すべて必須）。
    """
    return {
        "type": "function",
        "name": name,
        "description": description,
        "parameters": {
            "type": "object",
            "properties": properties,
            "required": list(properties),
            "additionalProperties": False,
        },
        "strict": True,
    }


_TEXT = {"type": "string"}
_OPTIONAL_TEXT = {"type": ["string", "null"]}
SPECS = [
    _tool(
        "lookup_transaction",
        "One transaction by its ID (for example T-0000189): amount, time, merchant, masked instrument, "
        "risk score with reason codes, alert, case and disputes.",
        txn_id=_TEXT,
    ),
    _tool(
        "device_history",
        "What is known about a device by its token (DEV_...): transactions, customers, merchants, alerts, "
        "log events such as declined payments, and fraud rings it links.",
        device_token=_TEXT,
    ),
    _tool(
        "merchant_profile",
        "One merchant by its ID (for example M-20431): activity of the last 7 days, open disputes, fraud "
        "rings, and the analysis of its refund rate with the cause (fraud, refund abuse, operational issue).",
        merchant_id=_TEXT,
    ),
    _tool(
        "dispute_status",
        "One dispute (chargeback) by its ID (for example CB-77812): status, deadline, hours left, the "
        "evidence that is required, on file and missing, the customer's history and the latest draft.",
        dispute_id=_TEXT,
    ),
    _tool(
        "deadlines_at_risk",
        "The open disputes that are overdue or will miss their response deadline within 48 hours.",
    ),
    _tool(
        "find_rings",
        "The suspected fraud rings, largest first: customers, merchants, transactions, alerts, time span, "
        "card ranges and the evidence for each link (shared devices, device families, declines from one "
        "subnet, mule accounts). Pass a merchant ID to get only the rings that touch that merchant.",
        merchant_id=_OPTIONAL_TEXT,
    ),
    _tool(
        "search_knowledge",
        "Search the internal policies, customer complaints and merchant evidence. Use it for questions "
        "about rules and procedures. kind is policy, complaint, evidence, or null for all. The other "
        "arguments narrow the search and are null when not needed: merchant_id, reason_code (a network's "
        "code as written on the dispute) and payment_method (card, upi, wallet, netbanking) apply to "
        "merchant evidence; received_from and received_to are days (YYYY-MM-DD) for evidence and "
        "complaints. A filter leaves out documents that do not have that field, so do not filter "
        "when looking for a policy.",
        question=_TEXT,
        kind={"type": ["string", "null"], "enum": ["policy", "complaint", "evidence", None]},
        merchant_id=_OPTIONAL_TEXT,
        reason_code=_OPTIONAL_TEXT,
        payment_method={"type": ["string", "null"], "enum": ["card", "upi", "wallet", "netbanking", None]},
        received_from=_OPTIONAL_TEXT,
        received_to=_OPTIONAL_TEXT,
    ),
    _tool(
        "draft_representment",
        "Assemble the evidence of a dispute and draft the representment letter with citations. The "
        "letter is shown to the user by the console; you get its status and what is missing.",
        dispute_id=_TEXT,
    ),
    _tool(
        "prepare_action",
        "Prepare the DRAFT of a proposal for a privileged action. Nothing is created or executed: the "
        "user sees the draft and decides whether to send it for approval. target is a merchant ID for "
        "payout_hold and block_merchant, a transaction ID for refund, a card token for block_card, a "
        "customer reference for block_account, a dispute ID for representment. amount is needed for a "
        "refund and optional for a payout_hold; days only for a payout_hold.",
        action_type={"type": "string", "enum": _ACTIONS},
        target=_TEXT,
        reason=_TEXT,
        amount={"type": ["number", "null"]},
        days={"type": ["integer", "null"]},
    ),
]


@dataclass(frozen=True)
class Toolbox:
    """The tools, bound to what they need: the access check, the workflow, search and the model.

    道具と、道具が必要とするもの: 権限の検査、ワークフロー、検索、モデル。
    """

    access: Access
    workflow: Workflow
    retriever: Retriever
    gateway: LlmGateway

    def run(
        self, connection: psycopg.Connection, user_id: str, call: ToolCall, now: datetime
    ) -> tuple[dict, dict]:
        """Run one tool call as a person. Out: what the model is told, and what is attached for the person.

        A refusal, a missing record and wrong arguments all come back as {"error": ...}: the
        model is told what happened and goes on. A refusal was recorded where it was raised.

        道具の呼び出しを1つ、ある人として実行する。出力: モデルに伝える内容と、本人のために添えるもの。
        断り、存在しない記録、誤った引数は、どれも {"error": ...} として返る:
        モデルは、何が起きたかを知らされ、先へ進む。断ったことは、断った場所で記録されている。
        """
        handler = getattr(self, f"_{call.name}", None)
        if handler is None:
            return {"error": "There is no such tool."}, {}
        try:
            inspect.signature(handler).bind(connection, user_id, now, **call.arguments)
        except TypeError:
            return {"error": "The tool was called with arguments it does not take."}, {}
        with tracing.span("copilot.tool", tool__name=call.name) as traced:
            try:
                found = handler(connection, user_id, now, **call.arguments)
                traced.set(tool__outcome="ok")
                return found
            except AccessDenied as denied:
                traced.set(tool__outcome="refused")
                return {"error": denied.reason}, {}
            except LookupError as missing:
                # Only a plain LookupError means "no such record"; a KeyError is a mistake in the code.
                # 「その記録はない」を意味するのは、素の LookupError だけ。KeyError は、コードの誤り。
                if type(missing) is not LookupError:
                    raise
                traced.set(tool__outcome="not_found")
                return {"error": "No such record."}, {}

    def _lookup_transaction(self, connection, user_id, now, txn_id: str) -> tuple[dict, dict]:
        """TOOL-01: one transaction. / 取引1件。"""
        return views.transaction_detail(connection, self.access, user_id, txn_id), {}

    def _device_history(self, connection, user_id, now, device_token: str) -> tuple[dict, dict]:
        """TOOL-02: the history of one device. / 端末1台の履歴。"""
        return views.device_history(connection, self.access, user_id, device_token), {}

    def _merchant_profile(self, connection, user_id, now, merchant_id: str) -> tuple[dict, dict]:
        """TOOL-03: one merchant with the refund analysis. / 加盟店1つと、返金の分析。"""
        return views.merchant_profile(connection, self.access, user_id, merchant_id, now), {}

    def _dispute_status(self, connection, user_id, now, dispute_id: str) -> tuple[dict, dict]:
        """TOOL-04: one dispute without the text of its documents. / 異議1件。文書の本文は含めない。"""
        found = views.get_dispute(connection, self.access, user_id, dispute_id)
        evidence = found["evidence"]
        if evidence is None:
            return {"dispute": found["dispute"]}, {}
        # What the customer's case found is shown on the screens and is not given to the model (ADR 0045).
        # 顧客の case が確かめたことは、画面に出すもので、モデルには渡さない（ADR 0045）。
        left_out = ("documents", "transaction", "found", "customer_case")
        told = {key: evidence[key] for key in evidence if key not in left_out}
        told["documents"] = [
            {"doc_id": d["doc_id"], "type": d["declared_type"], "read_by": d["extraction"]}
            for d in evidence["documents"]
        ]
        told["hours_left"] = round((evidence["due_at"] - now).total_seconds() / 3600, 1)
        told["latest_draft"] = None if found["draft"] is None else found["draft"]["status"]
        told["representment"] = found["representment"]
        return told, {}

    def _deadlines_at_risk(self, connection, user_id, now) -> tuple[dict, dict]:
        """Question 4: what is overdue or due within 48 hours. / 質問4: 期限切れと、48時間以内のもの。"""
        items = views.dispute_queue(connection, self.access, user_id, now, only_at_risk=True)
        keep = ("dispute_id", "merchant_id", "amount", "due_at", "hours_left", "missing_evidence")
        overdue = [item for item in items if item.get("bucket") == "overdue"]
        due_soon = [item for item in items if item.get("bucket") != "overdue"]
        # The totals come first and as a sentence: asked "which disputes", a model that is handed a
        # list of 15 and a count of 70 more sometimes answers with those two numbers and leaves the
        # total of 85 unsaid.
        # 合計を、最初に、文で渡す。「どの異議か」と聞かれたモデルは、15 件の一覧と「ほかに 70 件」を
        # 渡されると、その2つの数で答え、合計の 85 を言わないことがある。
        return {
            "as_of": now,
            "summary": (
                f"{len(due_soon)} open disputes are due within 48 hours and {len(overdue)} are already "
                "overdue. State these two totals in the answer."
            ),
            "due_within_48_hours": len(due_soon),
            "already_overdue": len(overdue),
            "listed_due_within_48_hours": min(len(due_soon), DISPUTES_SHOWN),
            "not_listed_due_within_48_hours": max(len(due_soon) - DISPUTES_SHOWN, 0),
            "listed_already_overdue": min(len(overdue), OVERDUE_SHOWN),
            "due_within_48_hours_soonest_first": [
                {key: item.get(key) for key in keep} for item in due_soon[:DISPUTES_SHOWN]
            ],
            "already_overdue_examples": [
                {key: item.get(key) for key in keep} for item in overdue[:OVERDUE_SHOWN]
            ],
            "note": "The lists are cut short. The dispute workbench of the console shows all of them.",
        }, {}

    def _find_rings(self, connection, user_id, now, merchant_id: str | None) -> tuple[dict, dict]:
        """Question 1: the rings, optionally those that touch one merchant.

        質問1: 不正グループ。加盟店を指定すると、その加盟店に関わるものだけ。
        """
        rings = views.list_rings(connection, self.access, user_id)
        if merchant_id:
            touching = {
                row[0]
                for row in connection.execute(
                    "SELECT DISTINCT rt.ring_id FROM ring_transactions rt JOIN transactions t USING (txn_id) "
                    "WHERE t.merchant_id = %s",
                    (merchant_id,),
                )
            }
            rings = [ring for ring in rings if ring["ring_id"] in touching]
        return {
            "rings_found": len(rings),
            "listed_below": min(len(rings), RINGS_SHOWN),
            "rings": [{"status": ring["status"]} | ring["summary"] for ring in rings[:RINGS_SHOWN]],
        }, {}

    def _search_knowledge(
        self,
        connection,
        user_id,
        now,
        question: str,
        kind: str | None = None,
        merchant_id: str | None = None,
        reason_code: str | None = None,
        payment_method: str | None = None,
        received_from: str | None = None,
        received_to: str | None = None,
    ) -> tuple[dict, dict]:
        """Search as the person; what customers and merchants wrote is cleaned of instructions.

        The search can be narrowed by merchant, reason code, payment method and the days a
        document was received. A day that is not a date ends the call with a sentence saying so.

        その人として検索する。顧客や加盟店が書いた文章からは、指示らしい文を取り除く。

        検索は、加盟店、reason code、支払い方法、文書を受け取った日で絞り込める。日付として読めない
        日が渡されたら、そう伝える文を返して終わる。
        """
        try:
            days = {
                "date_from": date.fromisoformat(received_from) if received_from else None,
                "date_to": date.fromisoformat(received_to) if received_to else None,
            }
        except ValueError:
            return {"error": "received_from and received_to must be days written as YYYY-MM-DD."}, {}
        filters = {
            "kinds": [kind] if kind else None,
            "merchant_id": merchant_id,
            "reason_code": reason_code,
            "payment_method": payment_method,
            **days,
        }
        filters = {name: value for name, value in filters.items() if value}
        result = scoped.search(connection, self.access, user_id, self.retriever, question, limit=5, **filters)
        hits = []
        for hit in result.hits:
            text = hit.text if hit.kind == "policy" else neutralise(hit.text)[0]
            hits.append(
                {
                    "doc_id": hit.doc_id,
                    "kind": hit.kind,
                    "title": hit.title,
                    "section": hit.section,
                    "text": text[:HIT_CHARACTERS],
                }
            )
        return {"hits": hits, "search_mode": result.mode}, {}

    def _draft_representment(self, connection, user_id, now, dispute_id: str) -> tuple[dict, dict]:
        """Question 2: draft with citations; the letter is attached for the person, not sent to the model.

        質問2: 出典つきで下書きする。反論文は、本人のために添える。モデルには送らない。
        """
        draft = views.draft_dispute(
            connection, self.access, user_id, dispute_id, self.gateway, self.retriever
        )
        told = {
            "dispute_id": dispute_id,
            "status": draft["status"],
            "missing_evidence": list(draft["missing"]),
            "claims_in_the_letter": len(draft["claims"]),
            "claims_dropped_by_the_check": len(draft["dropped"]),
            "sources_cited": list(draft["sources"]),
            "message": draft["message"],
            "note": "The letter is shown to the user below your answer. Do not repeat it.",
        }
        return told, {"draft": draft}

    def _prepare_action(
        self, connection, user_id, now, action_type: str, target: str, reason: str, amount, days
    ) -> tuple[dict, dict]:
        """Question 5: the draft of a proposal. Nothing is stored; the person decides.

        質問5: 提案の下書き。何も保存しない。決めるのは、本人。
        """
        from decimal import Decimal

        draft = self.workflow.preview(
            connection, user_id, action_type, target, reason, now=now,
            amount=None if amount is None else Decimal(str(amount)), days=days,
        )  # fmt: skip
        keep = (
            "action_type", "target", "amount", "days", "reason", "evidence", "impact", "rollback_plan",
            "required_approvals", "requires_level2", "approval_basis", "policy_version", "case_id",
        )  # fmt: skip
        proposal = {key: draft[key] for key in keep}
        told = {key: proposal[key] for key in keep if key not in ("impact", "rollback_plan")}
        told["note"] = (
            "This is a draft shown to the user. Nothing was created or executed. The user sends it for "
            "approval with a button; approvers then decide."
        )
        return told, {"proposal": proposal}


def as_text(label: str, output: dict) -> str:
    """A tool result as the text the model reads and that statements are checked against.

    道具の結果を、モデルが読み、主張と突き合わせる文章にする。
    """
    return json.dumps({"source": label} | output, default=str, ensure_ascii=False)
