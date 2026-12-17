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

from riskcopilot import tracing
from riskcopilot.access import case_files, dispute_steps, notes, scoped, uploads
from riskcopilot.access.control import Access
from riskcopilot.access.roles import (
    APPROVE_SINGLE,
    PROPOSE_REPRESENTMENT,
    READ_CASES,
    READ_DISPUTES,
    READ_RESTRICTED_NOTES,
    READ_TRANSACTIONS,
)
from riskcopilot.disputes import customer_case
from riskcopilot.disputes.deadlines import bucket_of, work_queue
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


# What the case list can be sorted by, and the column behind each name. Only these names reach
# the query, so a request can never put its own text into the ORDER BY.
# ケースの一覧を並べ替えられる項目と、その裏の列。問い合わせに入るのは、この名前だけ。
# だから、リクエストが自分の文字列を ORDER BY に入れることはできない。
CASE_SORTS = {
    "score": "c.max_score",
    "alerts": "c.alerts",
    "amount": "alert_amount",
    "last_alert": "c.last_alert_at",
    "opened": "c.opened_at",
    "closed": "c.closed_at",
}
_CASE_FILTER = (
    "c.status = %(status)s AND (NOT %(mine)s OR c.assigned_to = %(user)s) "
    "AND (NOT %(in_ring)s OR c.ring_id IS NOT NULL) AND (NOT %(unassigned)s OR c.assigned_to IS NULL) "
    "AND (NOT %(high)s OR EXISTS (SELECT 1 FROM alerts h WHERE h.case_id = c.case_id AND h.band = 'high'))"
)


def list_cases(
    connection: psycopg.Connection,
    access: Access,
    user_id: str,
    limit: int = 50,
    mine: bool = False,
    *,
    sort: str = "score",
    descending: bool = True,
    in_ring: bool = False,
    unassigned: bool = False,
    high: bool = False,
    offset: int = 0,
    closed: bool = False,
) -> list[dict]:
    """The open cases, sorted and filtered as the person asked; by default the highest score first.

    With `closed`, the closed cases instead, each with its outcome, when it was closed and by whom.

    In: how many and from which position; what to sort by (a name of `CASE_SORTS`) and in which
    direction; filters: only mine, only cases in a ring, only unassigned ones, only cases with a
    high-band alert. Out: the cases, each with the total amount of its alerted transactions
    (`alert_amount`) and up to three reason codes (`reasons`): rules that fired first, then the
    most frequent ones; the code that only names the type of transaction is left out.
    Example: sort="amount", in_ring=True -> the ring cases with the most money at stake first.

    開いているケースを、本人が頼んだとおりに並べ、絞り込んで返す。既定は、スコアの高い順。

    `closed` を付けると、代わりに閉じたケースを返す。それぞれに、outcome、閉じた時刻、閉じた人が付く。

    入力: 件数と開始位置、並べ替えの項目（`CASE_SORTS` の名前）と向き、絞り込み（自分の担当だけ、
    不正グループに属するものだけ、担当がいないものだけ、high のアラートがあるものだけ）。
    出力: ケース。それぞれに、アラートが出た取引の金額の合計（`alert_amount`）と、
    理由コードを 3 つまで（`reasons`）付ける: 当たったルールが先、そのあとは多い順。
    取引の種類を言うだけのコードは、入れない。
    """
    access.require(connection, user_id, READ_CASES, "cases")
    if sort not in CASE_SORTS:
        raise ValueError(f"unknown sort {sort!r}")
    direction = "DESC" if descending else "ASC"
    # The only parts of this text that vary are `_CASE_FILTER` (fixed) and a column of `CASE_SORTS`.
    # この文の中で変わるのは、`_CASE_FILTER`（固定の文）と、`CASE_SORTS` の列の名前だけ。
    query = (
        "SELECT c.case_id, c.customer_ref, c.status, c.opened_at, c.last_alert_at, "  # noqa: S608
        "c.alerts, c.max_score, "
        "c.ring_id, c.assigned_to, c.outcome, c.closed_at, c.closed_by, "
        "coalesce(s.amount, 0) AS alert_amount, "
        "(SELECT coalesce(array_agg(code ORDER BY rule DESC, n DESC, code), '{}') FROM ("
        " SELECT r AS code, count(*) AS n, r LIKE 'R\\_%%' AS rule FROM alerts a, unnest(a.reason_codes) r "
        " WHERE a.case_id = c.case_id AND r <> 'M_TRANSACTION_TYPE' "
        " GROUP BY r ORDER BY rule DESC, n DESC, r LIMIT 3) top) AS reasons "
        "FROM cases c LEFT JOIN (SELECT a.case_id, sum(t.amount) AS amount FROM alerts a "
        " JOIN transactions t USING (txn_id) GROUP BY a.case_id) s USING (case_id) "
        f"WHERE {_CASE_FILTER} "
        f"ORDER BY {CASE_SORTS[sort]} {direction}, c.max_score DESC, c.last_alert_at DESC, c.case_id "
        "LIMIT %(limit)s OFFSET %(offset)s"
    )
    with connection.cursor(row_factory=dict_row) as cursor:
        return cursor.execute(
            query,
            {
                "mine": mine, "user": user_id, "in_ring": in_ring, "unassigned": unassigned, "high": high,
                "limit": limit, "offset": offset, "status": "closed" if closed else "open",
            },
        ).fetchall()  # fmt: skip


def case_summary(
    connection: psycopg.Connection,
    access: Access,
    user_id: str,
    *,
    mine: bool = False,
    in_ring: bool = False,
    unassigned: bool = False,
    high: bool = False,
    closed: bool = False,
) -> dict:
    """How many open cases there are: in all, by kind, and matching the given filters.

    Out: {"open", "high", "in_ring", "unassigned", "mine", "closed", "matching"}. `closed` is the
    number of closed cases. `matching` is the size of the list that `list_cases` pages through
    with the same filters (the closed ones when `closed` is given).

    開いているケースの件数: 全体、種類ごと、そして、渡された絞り込みに合うもの。
    `closed` は、閉じたケースの件数。
    `matching` は、同じ絞り込みで `list_cases` がページに分けて返す一覧の、全体の件数。
    """
    access.require(connection, user_id, READ_CASES, "cases")
    # The only inserted part is the fixed text of `_CASE_FILTER`.
    # 差し込まれるのは、`_CASE_FILTER` の固定の文だけ。
    query = (
        "SELECT count(*) FILTER (WHERE c.status = 'open') AS open, "  # noqa: S608
        "count(*) FILTER (WHERE c.status = 'open' AND EXISTS (SELECT 1 FROM alerts h "
        "                 WHERE h.case_id = c.case_id AND h.band = 'high')) AS high, "
        "count(*) FILTER (WHERE c.status = 'open' AND c.ring_id IS NOT NULL) AS in_ring, "
        "count(*) FILTER (WHERE c.status = 'open' AND c.assigned_to IS NULL) AS unassigned, "
        "count(*) FILTER (WHERE c.status = 'open' AND c.assigned_to = %(user)s) AS mine, "
        "count(*) FILTER (WHERE c.status = 'closed') AS closed, "
        f"count(*) FILTER (WHERE {_CASE_FILTER}) AS matching "
        "FROM cases c"
    )
    parameters = {
        "mine": mine, "user": user_id, "in_ring": in_ring, "unassigned": unassigned, "high": high,
        "status": "closed" if closed else "open",
    }  # fmt: skip
    with connection.cursor(row_factory=dict_row) as cursor:
        return cursor.execute(query, parameters).fetchone()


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
        "assigned_to, outcome, closed_at, closed_by FROM cases WHERE case_id = %s",
        (case_id,),
    )
    if not found:
        raise LookupError(f"no case {case_id}")
    case = found[0]
    case["alert_list"] = _rows(
        connection,
        "SELECT a.alert_id, a.txn_id, a.score, a.band, a.reason_codes, a.raised_at, a.outcome, t.amount, "
        "t.currency, t.merchant_id, t.payment_method FROM alerts a JOIN transactions t USING (txn_id) "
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
    case["a2a"] = _rows(
        connection,
        "SELECT task_id::text, status, attempts, last_error, result, created_at, sent_at FROM a2a_outbox "
        "WHERE case_id = %s ORDER BY created_at",
        (case_id,),
    )
    case["files"] = (
        case_files.files_of(connection, access, user_id, case_id)
        if actor.may(READ_RESTRICTED_NOTES)
        else None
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


# What the dispute queue can be sorted by. "urgency" is the order of `work_queue`: overdue first,
# then by deadline.
# 異議の一覧を並べ替えられる項目。"urgency" は `work_queue` の順（期限切れが先、そのあと期限の近い順）。
DISPUTE_SORTS = ("urgency", "due", "amount", "merchant")
DISPUTE_BUCKETS = ("overdue", "due_soon", "later")


def _written_about(connection: psycopg.Connection) -> set[str]:
    """The open disputes a customer wrote about: a complaint names the dispute or its transaction.

    顧客が書いてきた、開いている異議: 苦情が、その異議か、その取引を名指ししている。
    """
    return {
        row[0]
        for row in connection.execute(
            "SELECT x.dispute_id FROM disputes x WHERE x.status = 'open' AND EXISTS ("
            "SELECT 1 FROM complaint_references r WHERE r.reference IN (x.txn_id, x.dispute_id))"
        )
    }


def _queue(
    connection: psycopg.Connection,
    now: datetime,
    bucket: str | None,
    incomplete: bool,
    written: bool = False,
    complete: bool = False,
    case: str | None = None,
) -> list:
    """The open disputes in urgency order, narrowed to a bucket, to those with missing evidence or
    to those whose evidence is complete, to those a customer wrote about, and to those whose
    customer's fraud case found `case` ("fraud", "false_alarm" or "open"; ADR 0045).

    開いている異議を、急ぐ順に。区分、証拠が足りないもの、証拠がそろっているもの、顧客が書いてきたもの、
    顧客の fraud case の判定が `case`（"fraud"、"false_alarm"、"open"）のものに絞る（ADR 0045）。
    """
    about = _written_about(connection) if written else set()
    found = customer_case.verdicts(connection) if case else {}
    return [
        item
        for item in work_queue(connection, now)
        if (bucket is None or item.bucket == bucket)
        and (not incomplete or not item.evidence_complete)
        and (not complete or item.evidence_complete)
        and (not written or item.dispute_id in about)
        and (not case or found.get(item.dispute_id, {}).get("verdict") == case)
    ]


def dispute_queue(
    connection: psycopg.Connection,
    access: Access,
    user_id: str,
    now: datetime,
    only_at_risk: bool = False,
    *,
    sort: str = "urgency",
    descending: bool = False,
    bucket: str | None = None,
    incomplete: bool = False,
    written: bool = False,
    complete: bool = False,
    case: str | None = None,
) -> list[dict]:
    """The open disputes, sorted and filtered as asked; by default the most urgent first.

    In: the moment to treat as now; `only_at_risk` for those overdue or due within 48 hours; what
    to sort by (a name of `DISPUTE_SORTS`) and the direction; a bucket ("overdue", "due_soon",
    "later"); `incomplete` for those with required evidence missing; `complete` for those with
    every required kind on file (the ones a response can be drafted for); `written` for those a
    customer wrote about; `case` for those whose customer's fraud case found that ("fraud",
    "false_alarm" or "open"; ADR 0045).
    Each row says in "customer_case" what the customer's fraud case found (the verdict, the case,
    who closed it and when, whether the disputed payment was one of its alerts), or None.
    A merchant user gets the disputes of their own merchant instead (without deadline buckets,
    and without anything about a fraud case).

    開いている異議を、頼まれたとおりに並べ、絞り込んで返す。既定は、急ぐものから。
    `only_at_risk` を付けると、期限切れか、48 時間以内に期限が来るものだけ。
    `complete` を付けると、必要な証拠がすべてそろっているもの（反論文を下書きできるもの）だけ。
    `case` を付けると、顧客の fraud case の判定がそれであるものだけ（ADR 0045）。
    各行の "customer_case" は、顧客の fraud case が確かめたこと（判定、case、閉じた人と時刻、
    異議のある支払いがそのアラートの 1 つだったか）。case がなければ None。
    加盟店ユーザーには、代わりに、自分の加盟店の異議を返す（fraud case のことは含めない）。
    """
    if not access.actor(connection, user_id).may(READ_DISPUTES):
        return scoped.list_disputes(connection, access, user_id)
    if sort not in DISPUTE_SORTS or (bucket is not None and bucket not in DISPUTE_BUCKETS):
        raise ValueError("unknown sort or bucket")
    if case is not None and case not in customer_case.VERDICTS:
        raise ValueError("unknown verdict of a case")
    items = _queue(connection, now, bucket, incomplete, written, complete, case)
    if only_at_risk:
        items = [item for item in items if item.bucket != "later"]
    keys = {"due": lambda i: i.due_at, "amount": lambda i: i.amount, "merchant": lambda i: i.merchant_id}
    if sort in keys:
        items = sorted(items, key=keys[sort], reverse=descending)
    elif descending:
        items = items[::-1]
    followed = _followed_up(connection)
    found = customer_case.verdicts(connection)
    return [
        asdict(item)
        | {"evidence_complete": item.evidence_complete, "hours_left": round(item.hours_left, 1)}
        | followed.get(item.dispute_id, NOT_FOLLOWED_UP)
        | {"customer_case": found.get(item.dispute_id)}
        for item in items
    ]


# What a dispute's row says when nobody has asked, decided or recorded anything yet.
# まだ誰も、依頼も、判断も、記録もしていない dispute の行に入れるもの。
NOT_FOLLOWED_UP = {"asked_at": None, "decision": None, "overdue_recorded": False}


def _followed_up(connection: psycopg.Connection) -> dict[str, dict]:
    """For each dispute with steps: when evidence was last asked for, the latest decision, and whether
    a missed deadline was recorded (ADR 0044).

    Example: {"CB-74162": {"asked_at": ..., "decision": "accept", "overdue_recorded": False}}.

    ステップのある dispute ごとに: 最後に証拠を依頼した時刻、最新の判断、過ぎた期限を記録したかどうか
    （ADR 0044）。
    """
    rows = connection.execute(
        "SELECT dispute_id, max(at) FILTER (WHERE kind = 'evidence_requested'), "
        "(array_agg(detail ->> 'decision' ORDER BY at DESC, step_id DESC) "
        "FILTER (WHERE kind = 'decided'))[1], "
        "coalesce(bool_or(kind = 'overdue_recorded'), false) FROM dispute_steps GROUP BY dispute_id"
    ).fetchall()
    return {
        dispute_id: {"asked_at": asked_at, "decision": decision, "overdue_recorded": recorded}
        for dispute_id, asked_at, decision, recorded in rows
    }


def dispute_summary(
    connection: psycopg.Connection,
    access: Access,
    user_id: str,
    now: datetime,
    *,
    bucket: str | None = None,
    incomplete: bool = False,
    written: bool = False,
    complete: bool = False,
    case: str | None = None,
) -> dict:
    """How many open disputes there are: in all, by deadline bucket, with missing evidence, with
    complete evidence, written about by a customer, by what the customer's fraud case found, and
    matching.

    Out: {"open", "overdue", "due_soon", "later", "incomplete", "complete", "written",
    "customer_case": {"fraud", "false_alarm", "open"}, "matching"}.

    開いている異議の件数: 全体、期限の区分ごと、証拠が足りないもの、顧客が書いてきたもの、
    顧客の fraud case の判定ごと、絞り込みに合うもの。
    """
    access.require(connection, user_id, READ_DISPUTES, "disputes")
    if case is not None and case not in customer_case.VERDICTS:
        raise ValueError("unknown verdict of a case")
    everything = work_queue(connection, now)
    found = customer_case.verdicts(connection)
    by_verdict = [found.get(item.dispute_id, {}).get("verdict") for item in everything]
    counts = {name: sum(1 for item in everything if item.bucket == name) for name in DISPUTE_BUCKETS}
    return {
        "open": len(everything),
        **counts,
        "incomplete": sum(1 for item in everything if not item.evidence_complete),
        "complete": sum(1 for item in everything if item.evidence_complete),
        "written": len(_written_about(connection)),
        "customer_case": {name: by_verdict.count(name) for name in customer_case.VERDICTS},
        "matching": len(_queue(connection, now, bucket, incomplete, written, complete, case)),
    }


def overview(connection: psycopg.Connection, access: Access, user_id: str, now: datetime) -> dict:
    """The few numbers the console shows next to its menu: only those this person may see.

    Nothing is refused or recorded here: a part the person's roles do not include is left out.
    Out: {"cases": {...}} for those who read cases, {"disputes": {...}} for those who read
    disputes, {"waiting": n} for approvers.

    コンソールがメニューの横に出す、少しの数字。その人に見えるものだけ。
    ここでは、断りも記録もしない: 役割に含まれない部分は、入れないだけ。
    """
    actor = access.actor(connection, user_id)
    numbers: dict = {}
    if actor.may(READ_CASES):
        numbers["cases"] = case_summary(connection, access, user_id)
    if actor.may(READ_DISPUTES):
        numbers["disputes"] = dispute_summary(connection, access, user_id, now)
    if actor.may(APPROVE_SINGLE):
        waiting = connection.execute(
            "SELECT count(*) FROM actions a WHERE a.status = 'proposed' AND a.requested_by <> %s "
            "AND NOT EXISTS (SELECT 1 FROM action_approvals d WHERE d.action_id = a.action_id "
            "                AND d.approver = %s)",
            (user_id, user_id),
        ).fetchone()[0]
        numbers["waiting"] = waiting
    return numbers


def get_dispute(
    connection: psycopg.Connection, access: Access, user_id: str, dispute_id: str, now: datetime | None = None
) -> dict:
    """One dispute: for staff the evidence pack and the latest draft, for a merchant user their own dispute.

    Both get what was submitted from the console for this dispute and what became of it. A
    merchant user gets the kinds of evidence that are needed, on file and missing, without the
    text of any document.

    Raises `LookupError` when staff ask for a dispute that does not exist. A merchant user who
    asks for another merchant's dispute is refused like for one that does not exist (recorded).

    Staff also get the steps people took about missing evidence and the deadline, and with `now`
    where the deadline stands ("overdue", "due_soon", "later"), so that the page offers the step
    that is possible without reading a clock of its own. A merchant user gets only what the
    operator asked them for (ADR 0044).

    Staff also get what the customer wrote about this payment (complaints by email, chat, form or
    call note), as stored: card numbers, names, emails and phone numbers were replaced by tokens
    when the message was taken in. A merchant user does not get these messages.

    異議1件: 社員には、証拠の一式と最新の下書き。加盟店ユーザーには、自分の異議。
    社員には、この支払いについて顧客が書いたもの（メール・チャット・フォーム・通話メモの苦情）も返す。
    保存してあるとおりの文章で、カード番号・氏名・メール・電話番号は、取り込みのときにトークンに置き換えてある。
    加盟店ユーザーには、これらを返さない。
    社員には、足りない証拠と期限について人がしたこと（ステップ）も返す。`now` を渡すと、期限が今どこに
    あるか（"overdue"、"due_soon"、"later"）も返す。ページが、自分の時計を読まずに、できる操作だけを
    出せるようにするため。加盟店ユーザーには、運営側から依頼されたことだけを返す（ADR 0044）。
    どちらにも、この異議にコンソールから出されたものと、その結果を返す。加盟店ユーザーには、必要な証拠の種類・
    そろっている種類・足りない種類を返す。文書の文章は返さない。
    社員が存在しない異議を求めたときは `LookupError`。加盟店ユーザーが他の加盟店の異議を求めたときは、
    存在しない異議のときと同じように断る（記録される）。
    """
    if not access.actor(connection, user_id).may(READ_DISPUTES):
        own = scoped.get_dispute(connection, access, user_id, dispute_id)
        return {
            "dispute": own,
            "evidence": None,
            "evidence_needed": uploads.evidence_needed(connection, dispute_id),
            # What the operator asked this merchant for (when, which documents, the note); nothing else.
            # 運営側がこの加盟店に依頼したもの（いつ、どの文書か、メモ）。それ以外は返さない。
            "evidence_requests": dispute_steps.requests_for_merchant(connection, dispute_id),
            "uploads": uploads.uploads_of(connection, access, user_id, dispute_id),
        }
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
    messages = _rows(
        connection,
        "SELECT doc_id, received_at, channel, subject, body FROM documents "
        "WHERE kind = 'complaint' AND doc_id = ANY(%s) ORDER BY received_at, doc_id",
        (pack.complaints,),
    )
    from riskcopilot.agents.findings import findings_of

    dispute = scoped.get_dispute(connection, access, user_id, dispute_id)
    return {
        "dispute": dispute,
        "deadline": bucket_of(dispute["due_at"], now) if now else None,
        "evidence": evidence,
        "messages": messages,
        "findings": findings_of(connection, dispute_id),
        # What people did about missing evidence and the deadline (ADR 0044).
        # 足りない証拠と期限について、人がしたこと（ADR 0044）。
        "steps": dispute_steps.steps_of(connection, dispute_id),
        "draft": drafts[0] if drafts else None,
        "representment": submitted[0] if submitted else None,
        "uploads": uploads.uploads_of(connection, access, user_id, dispute_id),
    }


def draft_dispute(
    connection: psycopg.Connection,
    access: Access,
    user_id: str,
    dispute_id: str,
    gateway: LlmGateway,
    retriever: Retriever,
) -> dict:
    """Draft the representment of a dispute as an analyst (step 6c does the work).

    Out: the result with its status ("drafted", "degraded", "insufficient_evidence", "not_found"),
    the letter, the claims that were kept and those that were dropped. The caller commits.

    アナリストとして、異議の反論を下書きする（中身は、ステップ 6c）。
    出力: 結果と、その状態、反論文、残した主張と落とした主張。確定は呼ぶ側。
    """
    access.require(connection, user_id, PROPOSE_REPRESENTMENT, f"dispute:{dispute_id}")
    with tracing.span("dispute.draft", dispute__id=dispute_id) as traced:
        drafted = draft_representment(connection, dispute_id, gateway, retriever)
        traced.set(
            draft__status=drafted.status, draft__claims_kept=len(drafted.claims),
            draft__claims_dropped=len(drafted.dropped),
        )  # fmt: skip
    return asdict(drafted)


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


# What the list of transactions can be sorted by, and the bands it can be narrowed to. Only these
# names reach the query.
# 取引の一覧を並べ替えられる項目と、絞り込める band。問い合わせに入るのは、この名前だけ。
TRANSACTION_SORTS = {"occurred": "t.occurred_at", "score": "s.score", "amount": "t.amount"}
BANDS = ("none", "review", "high")
_TRANSACTION_FILTER = (
    "(%(band)s::text IS NULL OR s.band = %(band)s) AND (%(find)s::text IS NULL "
    "OR t.txn_id = %(find)s OR t.customer_ref = %(find)s OR t.merchant_id = %(find)s)"
)


def list_transactions(
    connection: psycopg.Connection,
    access: Access,
    user_id: str,
    *,
    band: str | None = None,
    find: str | None = None,
    sort: str = "occurred",
    descending: bool = True,
    limit: int = 50,
    offset: int = 0,
) -> list[dict]:
    """Every scored transaction, also those that raised no alert, for staff who read transactions.

    In: a band to narrow to ("none": below the review threshold, so no alert), an ID to find (of
    a transaction, a customer or a merchant, matched exactly), what to sort by and where to start.
    Out: the transactions with their risk score, band, reasons and the case of their alert (if any).
    The card is given as its first six and last four digits, like everywhere else.
    Example: band="none", sort="score" -> the transactions closest to an alert that did not raise one.

    スコアの付いた取引すべて。アラートにならなかったものも含む。取引を読める社員向け。

    入力: 絞り込む band（"none": review のしきい値より下で、アラートにならなかったもの）、探す ID
    （取引・顧客・加盟店の ID。完全一致）、並べ替えの項目、開始位置。
    出力: 取引と、そのリスクスコア、band、理由、アラートのケース（あれば）。
    カードは、ほかの場所と同じく、先頭6桁と下4桁だけ。
    """
    access.require(connection, user_id, READ_TRANSACTIONS, "transactions")
    if sort not in TRANSACTION_SORTS or band not in (None, *BANDS):
        raise ValueError(f"unknown sort or band: {sort!r}, {band!r}")
    direction = "DESC" if descending else "ASC"
    # The only parts of this text that vary are the fixed filter and a column of `TRANSACTION_SORTS`.
    # この文の中で変わるのは、固定の絞り込みの文と、`TRANSACTION_SORTS` の列の名前だけ。
    query = (
        "SELECT t.txn_id, t.occurred_at, t.amount, t.currency, t.payment_method, t.txn_kind, "  # noqa: S608
        "t.merchant_id, t.customer_ref, t.card_bin, t.card_last4, s.score, s.band, s.reason_codes, a.case_id "
        "FROM transactions t JOIN scores s USING (txn_id) LEFT JOIN alerts a USING (txn_id) "
        f"WHERE {_TRANSACTION_FILTER} "
        f"ORDER BY {TRANSACTION_SORTS[sort]} {direction}, t.occurred_at DESC, t.txn_id "
        "LIMIT %(limit)s OFFSET %(offset)s"
    )
    return _rows(connection, query, {"band": band, "find": find or None, "limit": limit, "offset": offset})


def transaction_summary(
    connection: psycopg.Connection,
    access: Access,
    user_id: str,
    review_threshold: float,
    high_threshold: float,
    *,
    band: str | None = None,
    find: str | None = None,
) -> dict:
    """How many transactions were scored, by band, how many match the filters, and the thresholds.

    Out: {"all", "none", "review", "high", "matching", "review_threshold", "high_threshold"}.

    スコアの付いた取引の件数。band ごと、絞り込みに合うもの、そして、しきい値。
    """
    access.require(connection, user_id, READ_TRANSACTIONS, "transactions")
    if band not in (None, *BANDS):
        raise ValueError(f"unknown band: {band!r}")
    counted = dict(connection.execute("SELECT band, count(*) FROM scores GROUP BY band").fetchall())
    matching = connection.execute(
        f"SELECT count(*) FROM transactions t JOIN scores s USING (txn_id) WHERE {_TRANSACTION_FILTER}",  # noqa: S608
        {"band": band, "find": find or None},
    ).fetchone()[0]
    return {
        "all": sum(counted.values()),
        **{name: counted.get(name, 0) for name in BANDS},
        "matching": matching,
        "review_threshold": review_threshold,
        "high_threshold": high_threshold,
    }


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
