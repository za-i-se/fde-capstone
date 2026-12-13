"""Case work that needs a role: taking a case, and writing and reading investigation notes.

An investigation note is what a fraud analyst writes down about a case: what links the
customers, what was ruled out, what to watch. Notes are restricted. Only roles that may read them
get them, whether they ask for the notes of a case or search for words that a note contains.

A note is refused if it holds a clear value. Analysts write tokens and IDs, as everywhere else,
because a note is indexed for search like any other text.

役割が要るケースの作業: ケースを担当する、調査メモを書く・読む。

調査メモは、不正アナリストがケースについて書き留めるもの: 顧客どうしを結ぶもの、除外したこと、
注意して見ること。メモは制限つき。ケースのメモを求めたときも、メモにある言葉で検索したときも、
読んでよい役割にだけ返る。

平文の値を含むメモは、受け付けない。メモも、ほかの文章と同じように検索の索引に入る。だから、アナリストは、
ほかの場所と同じく、トークンと ID で書く。
"""

import uuid
from collections.abc import Callable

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
