"""Evidence a merchant user submits for a dispute of their own merchant.

Evidence comes from the merchant: the order confirmation, the proof of delivery, the customer's
history, the support notes. This module takes one file in and does as little with it as possible:

    who          a person whose role may submit evidence (a merchant user), for a dispute of their
                 own merchant only. Another merchant's dispute is refused with the same answer as a
                 dispute that does not exist, and the attempt is recorded
    which        an open dispute, one of the four kinds of evidence, at most ten files an hour
    what         a PDF, a PNG or a JPEG of at most 5 MB. The kind is read from the first bytes of
                 the content. The name and the type the browser sends are not used at all
    where        the file goes into the inbox folder under the upload's own ID, readable by the
                 service's user only. It is not opened here: parsing a file from outside is left
                 to the intake, which runs apart from the API (`riskcopilot.ingestion.intake`)

Nothing here reads the text of a file, and nothing a person may see comes from the file itself.
Every submission and every refusal is an audit row.

加盟店ユーザーが、自分の加盟店の異議に出す証拠。

証拠は、加盟店から来る: 注文の確認、配達の証明、顧客の履歴、サポートのメモ。このモジュールは、ファイルを
1つ受け取り、それに対して、できるだけ何もしない:

    誰が         証拠を出せる役割の人（加盟店ユーザー）。自分の加盟店の異議にだけ。他の加盟店の異議は、
                 存在しない異議と同じ答えで断り、その試みを記録する
    どれに       開いている異議。証拠の4種類のどれか。1時間に10ファイルまで
    何を         5 MB までの PDF、PNG、JPEG。種類は、中身の先頭のバイトから読む。ブラウザが送ってくる
                 名前と種類は、まったく使わない
    どこへ       ファイルは、受付の ID を名前にして、受け取り箱のフォルダに置く。読めるのは、サービスの
                 利用者だけ。ここでは開かない: 外から来たファイルの解析は、API とは別に動く取り込みの処理
                 （`riskcopilot.ingestion.intake`）に任せる

ここでは、ファイルの文章を読まない。人に見せるものは、ファイルそのものからは作らない。
受け付けたことも、断ったことも、すべて監査ログの行になる。
"""

import hashlib
import os
import uuid
from pathlib import Path

import psycopg
from psycopg.rows import dict_row

from riskcopilot.access import audit, scoped
from riskcopilot.access.control import Access
from riskcopilot.access.roles import READ_DISPUTES, SUBMIT_EVIDENCE
from riskcopilot.disputes.evidence import TITLES, assemble

MAX_BYTES = 5 * 1024 * 1024
MAX_PER_HOUR = 10
KINDS = tuple(TITLES)
# What a file is, by the bytes it starts with. Example: b"%PDF-1.7..." -> "pdf".
# ファイルが何であるかを、先頭のバイトから決める。
SIGNATURES = (("pdf", b"%PDF-"), ("png", b"\x89PNG\r\n\x1a\n"), ("jpeg", b"\xff\xd8\xff"))
SUFFIX = {"pdf": ".pdf", "png": ".png", "jpeg": ".jpg"}
ACTION = "evidence_submitted"


class UploadRejected(Exception):
    """The file was not taken. `reason` is a sentence that can be shown to the person.

    ファイルは受け取らなかった。`reason` は、本人に見せてよい文。
    """

    def __init__(self, reason: str) -> None:
        """Keep the reason. / 理由を持つ。"""
        super().__init__(reason)
        self.reason = reason


def format_of(content: bytes) -> str | None:
    """The format of a file by its first bytes, or None for anything that is not accepted.

    Example: b"%PDF-1.4 ..." -> "pdf"; b"MZ..." (a program named invoice.pdf) -> None.

    ファイルの形式を、先頭のバイトから決める。受け付けないものは None。
    """
    for name, signature in SIGNATURES:
        if content.startswith(signature):
            return name
    return None


def _own_open_dispute(
    connection: psycopg.Connection, access: Access, user_id: str, dispute_id: str
) -> tuple[str, str]:
    """Check the person and the dispute. Out: (the merchant's ID, the dispute's status).

    Refuses, and records, a person without the right, and a dispute that is not of the person's
    own merchant. That refusal reads the same whether the dispute exists or not.

    人と異議を確かめる。出力:（加盟店の ID、異議の状態）。
    権限のない人と、自分の加盟店のものではない異議は、断って記録する。その断りの文は、異議が存在しても
    しなくても同じ。
    """
    resource = f"dispute:{dispute_id}"
    actor = access.require(connection, user_id, SUBMIT_EVIDENCE, resource)
    row = connection.execute(
        "SELECT merchant_id, status FROM disputes WHERE dispute_id = %s", (dispute_id,)
    ).fetchone()
    if not actor.merchant_id or row is None or row[0] != actor.merchant_id:
        access.deny(
            connection, user_id, SUBMIT_EVIDENCE, resource, scoped.NOT_VISIBLE, exists=row is not None
        )
    return row[0], row[1]


def _refuse(access: Access, user_id: str, dispute_id: str, why: str) -> None:
    """Record a file that was not taken, and tell the person why.

    受け取らなかったファイルを記録し、本人に理由を伝える。
    """
    resource = f"dispute:{dispute_id}"
    audit.append_committed(
        access.audit_conninfo, user_id, ACTION, audit.DENIED, resource=resource, detail={"why": why}
    )
    raise UploadRejected(why)


def refuse_too_large(connection: psycopg.Connection, access: Access, user_id: str, dispute_id: str) -> None:
    """Refuse a body that was larger than the limit. The API stops reading such a body early.

    The person and the dispute are checked first, so that somebody who may not submit at all
    gets that refusal and not a hint about sizes.

    上限より大きかった本体を断る。API は、そういう本体を、途中で読むのをやめる。
    先に、人と異議を確かめる。そもそも出せない人には、大きさの話ではなく、その断りを返すため。
    """
    _own_open_dispute(connection, access, user_id, dispute_id)
    connection.rollback()
    _refuse(access, user_id, dispute_id, f"The file is larger than {MAX_BYTES // (1024 * 1024)} MB.")


def submit(
    connection: psycopg.Connection,
    access: Access,
    user_id: str,
    dispute_id: str,
    declared_type: str,
    content: bytes,
    inbox: Path,
) -> dict:
    """Take one file of evidence for a dispute. The caller commits.

    In: a connection, the person, the dispute, what the file is said to be, its bytes, and the
    inbox folder. Out: the upload as stored (its ID, format, size and the status "received").
    Raises `AccessDenied` (recorded) for a person or a dispute that is not entitled, and
    `UploadRejected` (recorded) for a file or a moment that is not accepted.

    異議の証拠のファイルを1つ受け取る。確定は呼ぶ側。
    入力: 接続、人、異議、ファイルが何であると言われたか、そのバイト列、受け取り箱のフォルダ。
    出力: 保存した受付（ID、形式、大きさ、状態 "received"）。
    権限のない人や異議には `AccessDenied`（記録される）。受け付けないファイルや時点には `UploadRejected`
    （記録される）。
    """
    merchant_id, status = _own_open_dispute(connection, access, user_id, dispute_id)
    kind = format_of(content)
    recent = connection.execute(
        "SELECT count(*) FROM evidence_uploads "
        "WHERE dispute_id = %s AND received_at > now() - interval '1 hour'",
        (dispute_id,),
    ).fetchone()[0]
    problem = None
    if status != "open":
        problem = "This dispute is no longer open, so it takes no more evidence."
    elif declared_type not in KINDS:
        problem = "Choose what the file is: " + ", ".join(KINDS).replace("_", " ") + "."
    elif not content:
        problem = "The file is empty."
    elif len(content) > MAX_BYTES:
        problem = f"The file is larger than {MAX_BYTES // (1024 * 1024)} MB."
    elif kind is None:
        problem = "Only PDF, PNG and JPEG files are accepted. The content of this file is none of them."
    elif recent >= MAX_PER_HOUR:
        problem = f"At most {MAX_PER_HOUR} files an hour can be submitted for one dispute. Try again later."
    if problem:
        connection.rollback()
        _refuse(access, user_id, dispute_id, problem)

    upload_id = uuid.uuid4()
    upload = {
        "upload_id": str(upload_id),
        "evidence_id": f"UP-{upload_id.hex[:12].upper()}",
        "dispute_id": dispute_id,
        "declared_type": declared_type,
        "format": kind,
        "size_bytes": len(content),
        "status": "received",
    }
    try:
        with connection.transaction():
            connection.execute(
                "INSERT INTO evidence_uploads (upload_id, evidence_id, dispute_id, merchant_id, uploaded_by, "
                "declared_type, format, size_bytes, sha256) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)",
                (
                    upload_id, upload["evidence_id"], dispute_id, merchant_id, user_id, declared_type, kind,
                    len(content), hashlib.sha256(content).hexdigest(),
                ),
            )  # fmt: skip
    except psycopg.errors.UniqueViolation:
        connection.rollback()
        _refuse(access, user_id, dispute_id, "This file was already submitted for this dispute.")

    # The file is named by the upload and can be read by the service's user only. `O_EXCL` refuses
    # a name that exists, so nothing in the inbox is ever overwritten.
    # ファイルの名前は受付から付け、サービスの利用者だけが読める。`O_EXCL` は、すでにある名前を断るので、
    # 受け取り箱の中のものが上書きされることはない。
    inbox.mkdir(parents=True, exist_ok=True, mode=0o700)
    handle = os.open(inbox / f"{upload_id}{SUFFIX[kind]}", os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(handle, "wb") as file:
        file.write(content)
    audit.append(
        connection, user_id, ACTION, resource=f"dispute:{dispute_id}",
        detail={k: upload[k] for k in ("upload_id", "declared_type", "format", "size_bytes")},
    )  # fmt: skip
    return upload


def uploads_of(connection: psycopg.Connection, access: Access, user_id: str, dispute_id: str) -> list[dict]:
    """What was submitted for a dispute and what became of it, newest first.

    Staff who read disputes see the uploads of any dispute; a merchant user those of a dispute of
    their own merchant. Anybody else, and any other dispute, gets an empty list: the caller has
    already decided whether the person may see the dispute at all.

    異議に出されたものと、その結果。新しい順。
    異議を読める社員は、どの異議の受付も見られる。加盟店ユーザーは、自分の加盟店の異議の受付だけ。
    それ以外の人と、それ以外の異議には、空の一覧を返す。その人が異議そのものを見てよいかは、呼ぶ側がすでに
    決めている。
    """
    actor = access.actor(connection, user_id)
    if not actor.may(READ_DISPUTES) and not (actor.may(SUBMIT_EVIDENCE) and actor.merchant_id):
        return []
    only_merchant = None if actor.may(READ_DISPUTES) else actor.merchant_id
    with connection.cursor(row_factory=dict_row) as cursor:
        return cursor.execute(
            "SELECT upload_id::text, declared_type, format, size_bytes, status, detail, received_at, "
            "finished_at FROM evidence_uploads WHERE dispute_id = %(dispute)s "
            "AND (%(merchant)s::text IS NULL OR merchant_id = %(merchant)s) "
            "ORDER BY received_at DESC LIMIT 50",
            {"dispute": dispute_id, "merchant": only_merchant},
        ).fetchall()


def evidence_needed(connection: psycopg.Connection, dispute_id: str) -> dict:
    """Which kinds of evidence a dispute needs, which are on file and which are missing.

    Kinds only: no text of any document. This is what a merchant user is shown.

    異議に必要な証拠の種類、そろっている種類、足りない種類。
    種類だけで、文書の文章は含めない。加盟店ユーザーに見せるのは、これ。
    """
    pack = assemble(connection, dispute_id)
    return {"required": list(pack.required), "on_file": list(pack.on_file), "missing": list(pack.missing)}
