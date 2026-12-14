"""What a person sees: cases, rings, disputes and merchants, read "as" a user.

The console and the copilot's tools both read through these functions, so both show a person
exactly what their roles allow and nothing else. Each function checks the permission first
(`Access.require`: a refusal is recorded), then returns plain dictionaries that hold tokens, IDs
and numbers only.

    cases      case queue and one case with its alerts, events and (for those who may) notes
    rings      the rings with their summaries, and one ring as a graph of customers and links
    disputes   the work queue, the evidence pack of one dispute, a new draft
    merchants  the profile of one merchant with the refund analysis

人に見えるもの: ケース、不正グループ、異議、加盟店を、「ある利用者として」読む。

コンソールも、コパイロットの道具も、この関数を通して読む。だから、どちらも、その人の役割が許すものだけを見せる。
どの関数も、最初に権限を確かめ（`Access.require`: 断ったことは記録される）、
そのあとで、トークン・ID・数字だけが入った素の辞書を返す。
"""

from dataclasses import asdict
from datetime import datetime

import psycopg
from psycopg.rows import dict_row

from riskcopilot.access import notes, scoped
from riskcopilot.access.control import Access
from riskcopilot.access.roles import (
    PROPOSE_REPRESENTMENT,
    READ_CASES,
    READ_DISPUTES,
    READ_RESTRICTED_NOTES,
    READ_TRANSACTIONS,
)
from riskcopilot.disputes.deadlines import at_risk, work_queue
from riskcopilot.disputes.drafting import draft_representment
from riskcopilot.disputes.evidence import assemble
from riskcopilot.llm.gateway import LlmGateway
from riskcopilot.monitoring.merchants import profile
from riskcopilot.retrieval.search import Retriever

# The column of `transactions` that holds the token of each kind of ring link.
# 不正グループのつながりの種類ごとに、そのトークンが入っている `transactions` の列。
_LINK_COLUMN = {
    "shared_device": "device_token",
    "device_family": "device_family_token",
    "mule_beneficiary": "beneficiary_token",
    "declines_burst": "subnet_token",
}
GRAPH_CUSTOMERS = 60


def _rows(connection: psycopg.Connection, query: str, parameters: tuple = ()) -> list[dict]:
    """Run a query and return its rows as dictionaries. / 問い合わせを実行し、行を辞書で返す。"""
    with connection.cursor(row_factory=dict_row) as cursor:
        return cursor.execute(query, parameters).fetchall()


# --- cases / ケース ---


def list_cases(
    connection: psycopg.Connection, access: Access, user_id: str, limit: int = 50, mine: bool = False
) -> list[dict]:
    """The open cases, highest score first; with `mine`, only those assigned to this person.

    開いているケースを、スコアの高い順に返す。`mine` を付けると、この人が担当するものだけ。
    """
    access.require(connection, user_id, READ_CASES, "cases")
    return _rows(
        connection,
        "SELECT case_id, customer_ref, status, opened_at, last_alert_at, alerts, max_score, ring_id, "
        "assigned_to FROM cases WHERE status = 'open' AND (NOT %s OR assigned_to = %s) "
        "ORDER BY max_score DESC, last_alert_at DESC, case_id LIMIT %s",
        (mine, user_id, limit),
    )


def get_case(connection: psycopg.Connection, access: Access, user_id: str, case_id: int) -> dict:
    """One case with its alerts, the customer's tokens, its history and, for those who may, its notes.

    Out: the case. `notes` is None for a person who may not read investigation notes (the list is
    not even counted for them). Raises `LookupError` for an unknown case.

    ケース1件と、そのアラート、顧客のトークン、履歴。読んでよい人には、調査メモも返す。
    調査メモを読めない人には、`notes` は None（件数も数えない）。知らないケースには `LookupError`。
    """
    actor = access.require(connection, user_id, READ_CASES, f"case:{case_id}")
    found = _rows(
        connection,
        "SELECT case_id, customer_ref, status, opened_at, last_alert_at, alerts, max_score, ring_id, "
        "assigned_to FROM cases WHERE case_id = %s",
        (case_id,),
    )
    if not found:
        raise LookupError(f"no case {case_id}")
    case = found[0]
    case["alert_list"] = _rows(
        connection,
        "SELECT a.alert_id, a.txn_id, a.score, a.band, a.reason_codes, a.raised_at, t.amount, t.currency, "
        "t.merchant_id, t.payment_method FROM alerts a JOIN transactions t USING (txn_id) "
        "WHERE a.case_id = %s ORDER BY a.raised_at DESC, a.alert_id LIMIT 50",
        (case_id,),
    )
    tokens = _rows(
        connection,
        "SELECT DISTINCT name_token, email_token, phone_token FROM transactions WHERE customer_ref = %s",
        (case["customer_ref"],),
    )
    case["contact_tokens"] = sorted({value for row in tokens for value in row.values() if value})
    case["events"] = _rows(
        connection,
        "SELECT kind, action_id, actor, summary, created_at FROM case_events WHERE case_id = %s "
        "ORDER BY event_id DESC LIMIT 50",
        (case_id,),
    )
    case["notes"] = (
        notes.read_notes(connection, access, user_id, case_id) if actor.may(READ_RESTRICTED_NOTES) else None
    )
    return case


# --- rings / 不正グループ ---


def list_rings(connection: psycopg.Connection, access: Access, user_id: str) -> list[dict]:
    """The rings that were not merged into another, largest first, each with its summary.

    ほかに吸収されていない不正グループを、大きい順に、要約つきで返す。
    """
    access.require(connection, user_id, READ_CASES, "rings")
    return _rows(
        connection,
        "SELECT ring_id, status, customers, transactions, alerts, merchants, first_seen, last_seen, summary "
        "FROM rings WHERE status <> 'merged' ORDER BY customers DESC, ring_id",
    )


def get_ring(connection: psycopg.Connection, access: Access, user_id: str, ring_id: str) -> dict:
    """One ring with its summary and a graph: the links as hubs, customers around them.

    Out: the ring with `graph` = {"nodes": [...], "edges": [...], "customers_shown", "customers_total"}.
    The graph shows at most 60 customers, those with the most links first; the summary counts all.
    Raises `LookupError` for an unknown ring.

    不正グループ1つと、その要約、グラフ: つながりを中心に、顧客をその周りに置く。
    グラフに出す顧客は 60 人まで（つながりの多い順）。要約は、全員を数えている。
    """
    access.require(connection, user_id, READ_CASES, f"ring:{ring_id}")
    found = _rows(
        connection,
        "SELECT ring_id, status, customers, transactions, alerts, merchants, first_seen, last_seen, summary "
        "FROM rings WHERE ring_id = %s",
        (ring_id,),
    )
    if not found:
        raise LookupError(f"no ring {ring_id}")
    ring = found[0]
    links = _rows(
        connection,
        "SELECT kind, token, customers, detail FROM ring_links WHERE ring_id = %s "
        "ORDER BY customers DESC, token",
        (ring_id,),
    )
    pairs: set[tuple[str, str]] = set()
    for kind, column in _LINK_COLUMN.items():
        wanted = [link["token"] for link in links if link["kind"] == kind]
        if not wanted:
            continue
        query = (
            f"SELECT DISTINCT t.customer_ref, t.{column} FROM transactions t "  # noqa: S608 - fixed column names
            f"JOIN ring_members m USING (customer_ref) WHERE m.ring_id = %s AND t.{column} = ANY (%s)"
        )
        pairs.update(connection.execute(query, (ring_id, wanted)).fetchall())
    degree: dict[str, int] = {}
    for customer, _ in pairs:
        degree[customer] = degree.get(customer, 0) + 1
    shown = set(sorted(degree, key=lambda customer: (-degree[customer], customer))[:GRAPH_CUSTOMERS])
    nodes = [
        {"id": link["token"], "type": link["kind"], "customers": link["customers"], "detail": link["detail"]}
        for link in links
    ] + [{"id": customer, "type": "customer"} for customer in sorted(shown)]
    edges = [{"source": customer, "target": token} for customer, token in sorted(pairs) if customer in shown]
    ring["graph"] = {
        "nodes": nodes,
        "edges": edges,
        "customers_shown": len(shown),
        "customers_total": ring["customers"],
    }
    return ring


# --- disputes / 異議 ---


def dispute_queue(
    connection: psycopg.Connection, access: Access, user_id: str, now: datetime, only_at_risk: bool = False
) -> list[dict]:
    """The open disputes, most urgent first; with `only_at_risk`, those overdue or due within 48 hours.

    A merchant user gets the disputes of their own merchant instead (without deadlines buckets).

    開いている異議を、急ぐものから返す。
    `only_at_risk` を付けると、期限切れか、48 時間以内に期限が来るものだけ。
    加盟店ユーザーには、代わりに、自分の加盟店の異議を返す。
    """
    if not access.actor(connection, user_id).may(READ_DISPUTES):
        return scoped.list_disputes(connection, access, user_id)
    items = at_risk(connection, now) if only_at_risk else work_queue(connection, now)
    return [
        asdict(item) | {"evidence_complete": item.evidence_complete, "hours_left": round(item.hours_left, 1)}
        for item in items
    ]


def get_dispute(connection: psycopg.Connection, access: Access, user_id: str, dispute_id: str) -> dict:
    """One dispute: for staff the evidence pack and the latest draft, for a merchant user their own dispute.

    Raises `LookupError` when staff ask for a dispute that does not exist. A merchant user who
    asks for another merchant's dispute is refused like for one that does not exist (recorded).

    異議1件: 社員には、証拠の一式と最新の下書き。加盟店ユーザーには、自分の異議。
    社員が存在しない異議を求めたときは `LookupError`。加盟店ユーザーが他の加盟店の異議を求めたときは、
    存在しない異議のときと同じように断る（記録される）。
    """
    if not access.actor(connection, user_id).may(READ_DISPUTES):
        return {"dispute": scoped.get_dispute(connection, access, user_id, dispute_id), "evidence": None}
    pack = assemble(connection, dispute_id)
    if not pack.found:
        raise LookupError(f"no dispute {dispute_id}")
    evidence = asdict(pack) | {
        "on_file": pack.on_file,
        "missing": pack.missing,
        "sufficient": pack.sufficient,
    }
    drafts = _rows(
        connection,
        "SELECT draft_id, created_at, status, letter, claims, dropped_claims, missing_evidence, sources, "
        "model, notes, prompt_version FROM drafts WHERE dispute_id = %s ORDER BY draft_id DESC LIMIT 1",
        (dispute_id,),
    )
    submitted = _rows(
        connection,
        "SELECT action_id, status FROM actions WHERE action_type = 'representment' AND target = %s "
        "AND status NOT IN ('rejected') ORDER BY proposed_at DESC LIMIT 1",
        (dispute_id,),
    )
    return {
        "dispute": scoped.get_dispute(connection, access, user_id, dispute_id),
        "evidence": evidence,
        "draft": drafts[0] if drafts else None,
        "representment": submitted[0] if submitted else None,
    }


def draft_dispute(
    connection: psycopg.Connection,
    access: Access,
    user_id: str,
    dispute_id: str,
    gateway: LlmGateway,
    retriever: Retriever,
) -> dict:
    """Draft the representment of a dispute as a dispute analyst (step 6c does the work).

    Out: the result with its status ("drafted", "degraded", "insufficient_evidence", "not_found"),
    the letter, the claims that were kept and those that were dropped. The caller commits.

    異議アナリストとして、異議の反論を下書きする（中身は、ステップ 6c）。
    出力: 結果と、その状態、反論文、残した主張と落とした主張。確定は呼ぶ側。
    """
    access.require(connection, user_id, PROPOSE_REPRESENTMENT, f"dispute:{dispute_id}")
    return asdict(draft_representment(connection, dispute_id, gateway, retriever))


# --- merchants / 加盟店 ---


def merchant_profile(
    connection: psycopg.Connection, access: Access, user_id: str, merchant_id: str, now: datetime
) -> dict:
    """The profile of a merchant with the refund analysis, for staff who read transactions.

    Raises `LookupError` for an unknown merchant.

    加盟店のプロフィールと、返金の分析。取引を読める社員にだけ返す。知らない加盟店には `LookupError`。
    """
    access.require(connection, user_id, READ_TRANSACTIONS, f"merchant:{merchant_id}")
    found = profile(connection, merchant_id, now)
    if found is None:
        raise LookupError(f"no merchant {merchant_id}")
    return found


# --- transactions and devices / 取引と端末 ---


def transaction_detail(connection: psycopg.Connection, access: Access, user_id: str, txn_id: str) -> dict:
    """One transaction as this person may see it, with its risk score, reasons, alert and case.

    A merchant user gets a transaction of their own merchant only. Raises `LookupError` for an
    unknown transaction (staff).

    その人が見てよい形の取引1件と、リスクスコア、理由、アラート、ケース。
    加盟店ユーザーには、自分の加盟店の取引だけ。知らない取引には `LookupError`（社員の場合）。
    """
    transaction = scoped.get_transaction(connection, access, user_id, txn_id)
    if transaction is None:
        raise LookupError(f"no transaction {txn_id}")
    scored = _rows(
        connection,
        "SELECT s.score, s.band, s.reason_codes, a.alert_id, a.case_id FROM scores s "
        "LEFT JOIN alerts a USING (txn_id) WHERE s.txn_id = %s",
        (txn_id,),
    )
    disputes = _rows(connection, "SELECT dispute_id, status FROM disputes WHERE txn_id = %s", (txn_id,))
    return transaction | {"risk": scored[0] if scored else None, "disputes": disputes}


def device_history(connection: psycopg.Connection, access: Access, user_id: str, device_token: str) -> dict:
    """What is known about a device, by its token: who used it, how often, declines, and ring links.

    Raises `LookupError` when no transaction and no log event carries the token.

    端末について、トークンから分かること: 誰が、何回使ったか、拒否、不正グループとのつながり。
    そのトークンを持つ取引もログもなければ `LookupError`。
    """
    access.require(connection, user_id, READ_TRANSACTIONS, f"device:{device_token}")
    used = _rows(
        connection,
        "SELECT count(*) AS transactions, count(DISTINCT t.customer_ref) AS customers, "
        "count(DISTINCT t.merchant_id) AS merchants, min(t.occurred_at) AS first_seen, "
        "max(t.occurred_at) AS last_seen, count(a.alert_id) AS alerts "
        "FROM transactions t LEFT JOIN alerts a USING (txn_id) WHERE t.device_token = %s",
        (device_token,),
    )[0]
    events = dict(
        connection.execute(
            "SELECT event, count(*) FROM log_events WHERE device_token = %s GROUP BY event", (device_token,)
        ).fetchall()
    )
    if not used["transactions"] and not events:
        raise LookupError(f"no device {device_token}")
    rings = _rows(
        connection,
        "SELECT l.ring_id, l.kind, l.customers FROM ring_links l JOIN rings r USING (ring_id) "
        "WHERE l.token = %s AND r.status <> 'merged'",
        (device_token,),
    )
    return used | {"device_token": device_token, "log_events": events, "rings": rings}
