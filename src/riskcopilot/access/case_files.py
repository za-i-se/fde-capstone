"""Files an analyst attaches to a case, and what people may read of them.

    who may attach   a person who writes investigation notes, on an open case
    who may read     a person who reads investigation notes (the same people as the notes)
    what is taken    a PDF, a PNG or a JPEG of at most 5 MB, judged by its first bytes; a PDF that
                     carries scripts, forms or embedded files is refused; ten files an hour a case
    what is read     never the file: the protected text the intake stores on the row, in which
                     card numbers, names, emails and phone numbers are tokens

The original is not kept and has no route out. A bank's letter or a screenshot may show a full
card number or a CVV; this system stores neither in any form, and a file that is not kept cannot
leak. Every attachment and every refusal is an audit row.

アナリストがケースに付けるファイルと、人がそれについて読めるもの。

    付けられる人   調査メモを書ける人。開いているケースに
    読める人       調査メモを読める人（メモと同じ人たち）
    受け取るもの   5 MB までの PDF・PNG・JPEG。先頭のバイトで判断する。スクリプト・フォーム・埋め込み
                   ファイルを持つ PDF は断る。1つのケースに1時間で10ファイルまで
    読まれるもの   ファイルそのものは読まれない。取り込みが行に保存する、保護した文章だけ。その中では、
                   カード番号・氏名・メール・電話番号はトークンになっている

元のファイルは残さず、外に出る道もない。銀行の手紙や画面の写しには、カード番号の全桁や CVV が写っている
ことがある。この仕組みは、どちらもどの形でも保存しない。残さないファイルは、漏れようがない。
付けたことも、断ったことも、すべて監査ログの行になる。
"""

import hashlib
import os
import uuid
from pathlib import Path

import psycopg
from psycopg.rows import dict_row

from riskcopilot.access import audit
from riskcopilot.access.control import Access
from riskcopilot.access.roles import READ_RESTRICTED_NOTES, WRITE_CASE_NOTES
from riskcopilot.access.uploads import MAX_BYTES, MAX_PER_HOUR, SUFFIX, UploadRejected, format_of
from riskcopilot.inspection.kinds import pdf_active_content

KINDS = ("bank_response", "merchant_correspondence", "screenshot", "other")
ACTION = "case_file_attached"
PREFIX = "case-"


def _refuse(access: Access, user_id: str, case_id: int, why: str) -> None:
    """Record a file that was not taken, and tell the person why.

    受け取らなかったファイルを記録し、本人に理由を伝える。
    """
    audit.append_committed(
        access.audit_conninfo, user_id, ACTION, audit.DENIED, resource=f"case:{case_id}", detail={"why": why}
    )
    raise UploadRejected(why)


def _open_case(connection: psycopg.Connection, access: Access, user_id: str, case_id: int) -> str:
    """Check that the person may attach files and that the case exists. Out: the case's status.

    その人がファイルを付けられること、ケースがあることを確かめる。出力: ケースの状態。
    """
    access.require(connection, user_id, WRITE_CASE_NOTES, f"case:{case_id}")
    found = connection.execute("SELECT status FROM cases WHERE case_id = %s", (case_id,)).fetchone()
    if found is None:
        raise LookupError(f"no case {case_id}")
    return found[0]


def refuse_too_large(connection: psycopg.Connection, access: Access, user_id: str, case_id: int) -> None:
    """Refuse a body larger than the limit, after checking the person and the case.

    上限より大きい本体を断る。先に、人とケースを確かめる。
    """
    _open_case(connection, access, user_id, case_id)
    connection.rollback()
    _refuse(access, user_id, case_id, f"The file is larger than {MAX_BYTES // (1024 * 1024)} MB.")


def attach(
    connection: psycopg.Connection,
    access: Access,
    user_id: str,
    case_id: int,
    kind: str,
    content: bytes,
    inbox: Path,
) -> dict:
    """Take one file for a case into the inbox, unopened. The caller commits.

    Out: the attachment as stored (its ID, kind, format, size and the status "received").
    Raises `AccessDenied` (recorded) for a person who may not, `LookupError` for an unknown case,
    and `UploadRejected` (recorded) for a file or a moment that is not accepted.

    ケースのファイルを1つ、開かずに受け取り箱へ受け取る。確定は呼ぶ側。
    出力: 保存した添付（ID、種類、形式、大きさ、状態 "received"）。
    できない人には `AccessDenied`（記録される）、知らないケースには `LookupError`、
    受け付けないファイルや時点には `UploadRejected`（記録される）。
    """
    status = _open_case(connection, access, user_id, case_id)
    form = format_of(content)
    recent = connection.execute(
        "SELECT count(*) FROM case_files WHERE case_id = %s AND received_at > now() - interval '1 hour'",
        (case_id,),
    ).fetchone()[0]
    problem = None
    if status != "open":
        problem = "This case is closed, so it takes no more files."
    elif kind not in KINDS:
        problem = "Choose what the file is: " + ", ".join(KINDS).replace("_", " ") + "."
    elif not content:
        problem = "The file is empty."
    elif len(content) > MAX_BYTES:
        problem = f"The file is larger than {MAX_BYTES // (1024 * 1024)} MB."
    elif form is None:
        problem = "Only PDF, PNG and JPEG files are accepted. The content of this file is none of them."
    elif form == "pdf" and pdf_active_content(content):
        problem = "The PDF carries scripts, forms or embedded files. Attach a plain copy of it."
    elif recent >= MAX_PER_HOUR:
        problem = f"At most {MAX_PER_HOUR} files an hour can be attached to one case. Try again later."
    if problem:
        connection.rollback()
        _refuse(access, user_id, case_id, problem)

    file_id = uuid.uuid4()
    attached = {
        "file_id": str(file_id), "case_id": case_id, "kind": kind, "format": form,
        "size_bytes": len(content), "status": "received",
    }  # fmt: skip
    try:
        with connection.transaction():
            connection.execute(
                "INSERT INTO case_files (file_id, case_id, uploaded_by, kind, format, size_bytes, sha256) "
                "VALUES (%s, %s, %s, %s, %s, %s, %s)",
                (file_id, case_id, user_id, kind, form, len(content), hashlib.sha256(content).hexdigest()),
            )
    except psycopg.errors.UniqueViolation:
        connection.rollback()
        _refuse(access, user_id, case_id, "This file is already attached to this case.")

    # Named by the attachment, readable by the service's user only, never overwritten (`O_EXCL`).
    # 添付の ID で名前を付け、サービスの利用者だけが読め、上書きされない（`O_EXCL`）。
    inbox.mkdir(parents=True, exist_ok=True, mode=0o700)
    handle = os.open(inbox / f"{PREFIX}{file_id}{SUFFIX[form]}", os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(handle, "wb") as file:
        file.write(content)
    audit.append(
        connection, user_id, ACTION, resource=f"case:{case_id}",
        detail={name: attached[name] for name in ("file_id", "kind", "format", "size_bytes")},
    )  # fmt: skip
    return attached


def files_of(connection: psycopg.Connection, access: Access, user_id: str, case_id: int) -> list[dict]:
    """The files of a case, oldest first, with their protected text once it is read.

    Only for a person who reads investigation notes. The text is the stored, protected one; the
    file itself is not kept.

    ケースのファイル。古い順。読み終わったものには、保護した文章が付く。
    調査メモを読める人にだけ。文章は保存してある保護したもの。ファイルそのものは残っていない。
    """
    access.require(connection, user_id, READ_RESTRICTED_NOTES, f"case:{case_id}:files")
    with connection.cursor(row_factory=dict_row) as cursor:
        return cursor.execute(
            "SELECT file_id::text, kind, format, size_bytes, status, detail, extraction, body, uploaded_by, "
            "received_at, finished_at FROM case_files WHERE case_id = %s ORDER BY received_at, file_id",
            (case_id,),
        ).fetchall()
