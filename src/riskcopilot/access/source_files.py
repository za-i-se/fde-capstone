"""Source files an administrator hands over in the console: taken unopened, read by the intake.

    the console sends a file -> `submit` checks the person, the name and the size, records the
    file as "received" and puts it, unopened, in the inbox -> the intake inspects it, takes in
    what passed and writes the outcome (ADR 0037) -> `listing` shows each file and what happened

The API never opens the file: what it may contain (a card number, a script, a planted
instruction) is the inspection's to judge, inside the intake. Only an administrator may hand
files over, and every file, taken or refused, is a line of the audit log.

管理者がコンソールから渡すソースのファイル: 開かずに受け取り、intake が読む。

API はファイルを開かない: 中に何があるか（カード番号、スクリプト、仕込まれた指示）を判断するのは、
intake の中の確認。ファイルを渡せるのは管理者だけで、受け取ったものも断ったものも、すべて監査ログの1行になる。
"""

import hashlib
import os
import re
import uuid
from pathlib import Path

import psycopg
from psycopg.rows import dict_row

from riskcopilot.access import audit
from riskcopilot.access.control import Access
from riskcopilot.access.roles import SUBMIT_SOURCE_FILES
from riskcopilot.access.uploads import MAX_BYTES, UploadRejected

ACTION = "source_file_submitted"
PREFIX = "source-"
MAX_PER_HOUR = 30
# What the receiving desk reads: records (transactions, chargebacks, logs), mail, text and PDFs,
# and zip archives of them. The name only routes the file; the inspection decides by the content.
# 受け取りが読むもの: レコード（取引、チャージバック、ログ）、メール、文章、PDF、それらの zip。
# 名前はファイルの行き先を決めるだけ。決めるのは、中身を見る確認。
SUFFIXES = (".csv", ".json", ".jsonl", ".xml", ".txt", ".eml", ".pdf", ".zip")
_UNSAFE = re.compile(r"[^A-Za-z0-9._-]+")


def safe_name(name: str) -> str:
    """The file's own name, kept to letters, digits, dots, dashes and underscores, at most 120.

    Example: "../Payments (Dec).CSV" -> "Payments_Dec.csv". The folder part is dropped.

    ファイルの名前を、英数字・点・ハイフン・下線だけにし、120 文字までにする。フォルダーの部分は捨てる。
    """
    base = Path(name.replace("\\", "/")).name
    stem, suffix = os.path.splitext(base)
    cleaned = _UNSAFE.sub("_", stem).strip("._") or "file"
    return f"{cleaned[: 120 - len(suffix)]}{suffix.lower()}"


def _refuse(access: Access, user_id: str, name: str, why: str) -> None:
    """Record a file that was not taken, and tell the person why.

    受け取らなかったファイルを記録し、本人に理由を伝える。
    """
    audit.append_committed(
        access.audit_conninfo, user_id, ACTION, audit.DENIED, resource="source_files",
        detail={"name": name, "why": why},
    )  # fmt: skip
    raise UploadRejected(why)


def refuse_too_large(connection: psycopg.Connection, access: Access, user_id: str, name: str) -> None:
    """Refuse a body larger than the limit, after checking the person.

    上限より大きい本体を断る。先に、人を確かめる。
    """
    access.require(connection, user_id, SUBMIT_SOURCE_FILES, "source_files")
    connection.rollback()
    _refuse(access, user_id, safe_name(name), f"The file is larger than {MAX_BYTES // (1024 * 1024)} MB.")


def submit(
    connection: psycopg.Connection, access: Access, user_id: str, name: str, content: bytes, inbox: Path
) -> dict:
    """Take one source file into the inbox, unopened. The caller commits.

    Out: the file as recorded (ID, name, size, status "received"). Raises `AccessDenied`
    (recorded) for a person who may not, and `UploadRejected` (recorded) for a file that is not
    accepted: empty, too large, a kind of name the desk does not read, or too many in an hour.

    ソースのファイルを1つ、開かずに受け取り箱へ受け取る。確定は呼ぶ側。
    出力: 記録したファイル（ID、名前、大きさ、状態 "received"）。できない人には `AccessDenied`（記録される）。
    受け付けないファイル（空、大きすぎる、読まない種類の名前、1時間に多すぎる）には `UploadRejected`
    （記録される）。
    """
    access.require(connection, user_id, SUBMIT_SOURCE_FILES, "source_files")
    cleaned = safe_name(name)
    recent = connection.execute(
        "SELECT count(*) FROM source_files WHERE received_at > now() - interval '1 hour'"
    ).fetchone()[0]
    problem = None
    if not content:
        problem = "The file is empty."
    elif len(content) > MAX_BYTES:
        problem = f"The file is larger than {MAX_BYTES // (1024 * 1024)} MB."
    elif not cleaned.endswith(SUFFIXES):
        problem = "Only " + ", ".join(SUFFIXES) + " files are taken in."
    elif recent >= MAX_PER_HOUR:
        problem = f"At most {MAX_PER_HOUR} source files an hour are taken in. Try again later."
    if problem:
        connection.rollback()
        _refuse(access, user_id, cleaned, problem)

    file_id = uuid.uuid4()
    connection.execute(
        "INSERT INTO source_files (file_id, name, size_bytes, sha256, uploaded_by) "
        "VALUES (%s, %s, %s, %s, %s)",
        (file_id, cleaned, len(content), hashlib.sha256(content).hexdigest(), user_id),
    )
    # Named by the file's ID, readable by the service's user only, never overwritten (`O_EXCL`).
    # ファイルの ID で名前を付け、サービスの利用者だけが読め、上書きされない（`O_EXCL`）。
    inbox.mkdir(parents=True, exist_ok=True, mode=0o700)
    handle = os.open(inbox / path_name(file_id, cleaned), os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(handle, "wb") as file:
        file.write(content)
    taken = {"file_id": str(file_id), "name": cleaned, "size_bytes": len(content), "status": "received"}
    audit.append(connection, user_id, ACTION, resource="source_files", detail=taken)
    return taken


def path_name(file_id: uuid.UUID | str, name: str) -> str:
    """The name of a waiting file in the inbox: the prefix, the ID and the file's own name.

    受け取り箱で待つファイルの名前: 接頭辞、ID、ファイル自身の名前。
    """
    return f"{PREFIX}{file_id}__{name}"


def listing(connection: psycopg.Connection, access: Access, user_id: str, limit: int = 50) -> list[dict]:
    """The latest source files and what happened to each, newest first. Administrators only.

    最近のソースのファイルと、それぞれに起きたこと。新しい順。管理者だけ。
    """
    access.require(connection, user_id, SUBMIT_SOURCE_FILES, "source_files")
    with connection.cursor(row_factory=dict_row) as cursor:
        return cursor.execute(
            "SELECT file_id::text, name, size_bytes, uploaded_by, received_at, status, result, finished_at "
            "FROM source_files ORDER BY received_at DESC, file_id LIMIT %s",
            (limit,),
        ).fetchall()
