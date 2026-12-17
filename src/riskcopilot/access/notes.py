"""Case work that needs a role: taking a case, closing it with an outcome, and investigation notes.

An investigation note is what an analyst writes down about a case: what links the
customers, what was ruled out, what to watch. Notes are restricted. Only roles that may read them
get them, whether they ask for the notes of a case or search for words that a note contains.

A note is refused if it holds a clear value. Analysts write tokens and IDs, as everywhere else,
because a note is indexed for search like any other text.

役割が要るケースの作業: ケースを担当する、outcome を付けて閉じる、調査メモを書く・読む。

調査メモは、アナリストがケースについて書き留めるもの: 顧客どうしを結ぶもの、除外したこと、
注意して見ること。メモは制限つき。ケースのメモを求めたときも、メモにある言葉で検索したときも、
読んでよい役割にだけ返る。

平文の値を含むメモは、受け付けない。メモも、ほかの文章と同じように検索の索引に入る。だから、アナリストは、
ほかの場所と同じく、トークンと ID で書く。
"""

import uuid
from collections.abc import Callable, Sequence
from datetime import datetime

import psycopg
from psycopg.rows import dict_row

from riskcopilot.access import audit
from riskcopilot.access.control import Access
from riskcopilot.access.roles import READ_RESTRICTED_NOTES, WORK_CASES, WRITE_CASE_NOTES
from riskcopilot.protection.text import remaining_shapes
from riskcopilot.retrieval.indexer import index_document


class NoteRejected(Exception):
    """The note was not stored. The message says why and can be shown to the author.

    メモは保存されなかった。メッセージに理由があり、書いた人に見せてよい。
    """


def note_as_document(note_id: str, case_id: int, body: str) -> dict:
    """A note in the shape the indexer reads documents in. / メモを、索引を作る処理が文書を読む形にする。"""
    return {
        "doc_id": note_id,
        "kind": "case_note",
        "subject": f"Investigation note on case {case_id}",
        "body": body,
        "dispute_id": None,
        "merchant_id": None,
        "declared_type": None,
        "extraction": "direct",
    }


def assign_case(
    connection: psycopg.Connection, access: Access, user_id: str, case_id: int, assignee: str | None = None
) -> None:
    """Assign a case to an analyst (by default: take it oneself). Both people must work cases.

    ケースを、アナリストに割り当てる（既定では、自分が担当する）。どちらも、ケースを担当できる人でなければならない。
    """
    resource = f"case:{case_id}"
    access.require(connection, user_id, WORK_CASES, resource)
    assignee = assignee or user_id
    if not access.actor(connection, assignee).may(WORK_CASES):
        access.deny(
            connection, user_id, WORK_CASES, resource, "The assignee does not work cases.", assignee=assignee
        )
    updated = connection.execute(
        "UPDATE cases SET assigned_to = %s WHERE case_id = %s RETURNING case_id", (assignee, case_id)
    ).fetchone()
    if updated is None:
        raise LookupError(f"no case {case_id}")
    audit.append(connection, user_id, "case_assigned", resource=resource, detail={"assignee": assignee})


# What a closed case can say about its alerts. / 閉じたケースが、そのアラートについて言えること。
OUTCOMES = ("fraud", "false_alarm")
NO_SUCH_CASE = "No such case."


def close_case(
    connection: psycopg.Connection,
    access: Access,
    user_id: str,
    case_id: int,
    outcome: str,
    now: datetime,
    not_fraud: Sequence[str] = (),
) -> None:
    """Close a case with what was found: `fraud` or `false_alarm`. Only its assignee can.

    `not_fraud` are the transaction IDs of alerts of this case that were not fraud, in a case
    closed as fraud: each alert gets its own outcome (migration 0030), and at least one stays fraud.
    Example: close_case(connection, access, "u-analyst-1", 12, "fraud", now, ["T-000123"]).

    The database decides and writes (function `close_case`, migrations 0018 and 0030): the case and its
    alerts are closed and an audit row is written, in one transaction. Closed as fraud, the message
    to the dispute agent is written to the outbox in the same transaction. A refusal changes
    nothing and is recorded as a refusal. `now` is the application's clock, the one the
    case's other times are on. Raises `LookupError` for an unknown case, `ValueError` for an
    unknown outcome, `AccessDenied` with a sentence for the person otherwise.

    ケースを、確かめた結果を付けて閉じる: `fraud` か `false_alarm`。閉じられるのは、担当者だけ。

    `not_fraud` は、不正として閉じるケースの alert のうち、不正ではなかった取引の ID。alert は、それぞれ
    自分の outcome を持つ（migration 0030）。少なくとも1件は、不正のまま残す。

    判断と書き込みは、データベースが行う（関数 `close_case`、migration 0018）: ケースとそのアラートを
    閉じ、監査ログに1行書く。1つのトランザクションで行う。不正として閉じたときは、dispute のエージェントへの
    メッセージも、同じトランザクションで outbox に書く。断ったときは、何も変えず、断ったことを
    記録する。`now` は、アプリの時計。ケースのほかの時刻と同じ時計。知らないケースには `LookupError`、
    知らない outcome には `ValueError`、それ以外で断るときは、本人に見せてよい文を持った `AccessDenied`。
    """
    resource = f"case:{case_id}"
    access.require(connection, user_id, WORK_CASES, resource)
    if outcome not in OUTCOMES:
        raise ValueError(f"unknown outcome {outcome!r}")
    closed, why = connection.execute(
        "SELECT closed, why FROM close_case(%s, %s, %s, %s, %s)",
        (user_id, case_id, outcome, now, list(not_fraud)),
    ).fetchone()
    if why == NO_SUCH_CASE:
        raise LookupError(f"no case {case_id}")
    if not closed:
        access.deny(connection, user_id, "case_closed", resource, why, outcome=outcome)
    if outcome == "fraud":
        # The dispute side is told in the same transaction: a case closed as fraud and its message
        # to the dispute agent exist together or not at all (ADR 0039).
        # dispute の側には、同じトランザクションで伝える: 不正として閉じたケースと、dispute のエージェントへの
        # メッセージは、両方あるか、どちらもないか（ADR 0039）。
        from riskcopilot.agents.outbox import enqueue

        enqueue(connection, case_id, user_id, now)


def add_note(
    connection: psycopg.Connection,
    access: Access,
    user_id: str,
    case_id: int,
    body: str,
    finds_names: Callable[[str], bool] | None = None,
) -> str:
    """Store an investigation note on a case and make it searchable for those who may read it.

    In: a connection (the caller commits), who writes, the case, the text, and optionally a
    function that says whether a text holds a person's name. Out: the note's ID.
    Raises `NoteRejected` when the text holds a clear value.

    ケースに調査メモを保存し、読んでよい人が検索できるようにする。

    入力: 接続（確定は呼ぶ側）、書く人、ケース、文章。任意で、文章に人の氏名があるかどうかを答える関数。
    出力: メモの ID。文章に平文の値があるときは、`NoteRejected` を出す。
    """
    resource = f"case:{case_id}:notes"
    access.require(connection, user_id, WRITE_CASE_NOTES, resource)
    body = body.strip()
    if remaining_shapes(body) or (finds_names is not None and finds_names(body)):
        raise NoteRejected("A note must not hold personal or card data. Use the token or the ID instead.")
    if not body:
        raise NoteRejected("The note is empty.")
    if connection.execute("SELECT 1 FROM cases WHERE case_id = %s", (case_id,)).fetchone() is None:
        raise LookupError(f"no case {case_id}")
    note_id = f"note:{uuid.uuid4().hex[:12]}"
    connection.execute(
        "INSERT INTO case_notes (note_id, case_id, author, body) VALUES (%s, %s, %s, %s)",
        (note_id, case_id, user_id, body),
    )
    index_document(connection, note_as_document(note_id, case_id, body))
    audit.append(connection, user_id, "case_note_added", resource=resource, detail={"note_id": note_id})
    return note_id


def read_notes(connection: psycopg.Connection, access: Access, user_id: str, case_id: int) -> list[dict]:
    """The investigation notes of a case, oldest first, for a person who may read restricted notes.

    ケースの調査メモを、古い順に返す。制限つきのメモを読んでよい人にだけ。
    """
    access.require(connection, user_id, READ_RESTRICTED_NOTES, f"case:{case_id}:notes")
    with connection.cursor(row_factory=dict_row) as cursor:
        return cursor.execute(
            "SELECT note_id, case_id, author, body, created_at FROM case_notes WHERE case_id = %s "
            "ORDER BY created_at, note_id",
            (case_id,),
        ).fetchall()
