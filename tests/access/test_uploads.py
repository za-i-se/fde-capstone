"""Evidence submitted by a merchant user: who may, what is taken, and what the intake makes of it.

加盟店ユーザーが出す証拠: 誰が出せるか、何を受け取るか、取り込みの処理がそれをどうするか。
"""

import stat

import numpy as np
import psycopg
import pytest

from datagen.render import as_pdf, as_scan
from riskcopilot.access import scoped, uploads
from riskcopilot.access.control import AccessDenied
from riskcopilot.access.uploads import UploadRejected
from riskcopilot.disputes.evidence import assemble
from riskcopilot.ingestion import intake
from riskcopilot.ingestion.documents import ocr_available
from riskcopilot.protection import Tokenizer
from riskcopilot.protection.text import remaining_shapes
from tests.access.conftest import ANALYST_1, MERCHANT_A_USER, MERCHANT_B_USER, SUPPORT
from tests.conftest import TOKEN_KEY, VAULT_KEY

CUSTOMER = "Meenakshi Raghunathan"
EMAIL = "meenakshi.raghunathan@mail.example"
PHONE = "+91 98450 12345"


def delivery_proof(dispute_id: str) -> list:
    """A proof of delivery that names a customer and how to reach them.

    顧客と連絡先が入った、配達の証明。
    """
    return [
        ("title", "Proof of delivery"),
        ("fields", [("Customer", CUSTOMER), ("Email", EMAIL), ("Phone", PHONE), ("Dispute", dispute_id)]),
        ("para", f"The parcel was handed to {CUSTOMER} at the door and signed for on 21 November 2026."),
    ]


@pytest.fixture
def desk(db, tmp_path):
    """An open dispute of merchant A that lacks its proof of delivery, an inbox, and a clean slate after.

    Out: (the world, the dispute's ID, the inbox folder). What a test committed is removed again.

    加盟店 A の、配達の証明が足りない、開いている異議。受け取り箱。終わったら、元に戻す。
    出力:（舞台、異議の ID、受け取り箱のフォルダ）。テストが確定したものは、消す。
    """
    dispute_id = db.owner.execute(
        "SELECT d.dispute_id FROM disputes d WHERE d.merchant_id = %s AND d.status = 'open' AND NOT EXISTS ("
        "SELECT 1 FROM documents e WHERE e.dispute_id = d.dispute_id AND e.declared_type = 'delivery_proof') "
        "ORDER BY d.dispute_id LIMIT 1",
        (db.merchant_a,),
    ).fetchone()
    if dispute_id is None:
        dispute_id = (db.dispute_a,)
        db.owner.execute(
            "DELETE FROM documents WHERE dispute_id = %s AND declared_type = 'delivery_proof'", dispute_id
        )
        db.owner.execute("UPDATE disputes SET status = 'open' WHERE dispute_id = %s", dispute_id)
        db.owner.commit()
    db.owner.rollback()
    yield db, dispute_id[0], tmp_path / "inbox"
    db.app.rollback()
    db.owner.rollback()
    db.owner.execute("DELETE FROM chunks WHERE doc_id LIKE 'evidence:UP-%'")
    db.owner.execute("DELETE FROM documents WHERE doc_id LIKE 'evidence:UP-%'")
    db.owner.execute("DELETE FROM evidence_uploads")
    db.owner.commit()


def refused(attempt) -> str:
    """Make an attempt that must be refused as a file and return what the person is told.

    ファイルとして断られなければならない試みを行い、本人に伝える文を返す。
    """
    with pytest.raises(UploadRejected) as rejected:
        attempt()
    return rejected.value.reason


def test_merchant_user_submits_a_file_for_a_dispute_of_their_own_merchant(desk, audit_of):
    """The file lands in the inbox under the upload's ID, unreadable to others; a row and an audit row say so.

    ファイルは、受付の ID を名前にして、受け取り箱に置かれる。ほかの利用者には読めない。
    受付の行と、監査ログの行が、それを示す。
    """
    db, dispute_id, inbox = desk
    content = as_pdf(delivery_proof(dispute_id), "Proof of delivery")

    taken = uploads.submit(db.app, db.access, MERCHANT_A_USER, dispute_id, "delivery_proof", content, inbox)
    db.app.commit()

    stored = list(inbox.iterdir())
    assert [file.name for file in stored] == [f"{taken['upload_id']}.pdf"]
    assert stored[0].read_bytes() == content
    assert stat.S_IMODE(stored[0].stat().st_mode) == 0o600
    assert (taken["status"], taken["format"], taken["size_bytes"]) == ("received", "pdf", len(content))
    listed = uploads.uploads_of(db.app, db.access, MERCHANT_A_USER, dispute_id)
    assert [(row["upload_id"], row["status"]) for row in listed] == [(taken["upload_id"], "received")]
    last = audit_of(MERCHANT_A_USER)[-1]
    assert last[:3] == ("evidence_submitted", "done", f"dispute:{dispute_id}")
    assert last[3]["upload_id"] == taken["upload_id"]


def test_another_merchants_dispute_and_one_that_does_not_exist_are_refused_alike(desk, audit_of):
    """NEG-02 for writing: changing the ID to another merchant's dispute takes no file, and says nothing.

    The answer is the same sentence for a dispute of another merchant and for an ID that does not
    exist; only the audit row knows the difference. No file is written and no row stored.

    書き込みについての NEG-02: ID を他の加盟店の異議に書き換えても、ファイルは受け取らず、何も教えない。
    他の加盟店の異議にも、存在しない ID にも、同じ文で答える。違いを知っているのは、監査ログの行だけ。
    ファイルは書かれず、行も保存されない。
    """
    db, dispute_id, inbox = desk
    content = as_pdf(delivery_proof(dispute_id), "Proof of delivery")
    told = []
    for target in (db.dispute_b, "CB-00000"):
        with pytest.raises(AccessDenied) as denied:
            uploads.submit(db.app, db.access, MERCHANT_A_USER, target, "delivery_proof", content, inbox)
        told.append(denied.value.reason)
        last = audit_of(MERCHANT_A_USER)[-1]
        assert last[:3] == ("submit_evidence", "denied", f"dispute:{target}")
        assert last[3]["exists"] is (target == db.dispute_b)

    assert told == [scoped.NOT_VISIBLE, scoped.NOT_VISIBLE]
    assert not inbox.exists()
    assert db.owner.execute("SELECT count(*) FROM evidence_uploads").fetchone()[0] == 0
    assert uploads.uploads_of(db.app, db.access, MERCHANT_B_USER, dispute_id) == []


def test_staff_do_not_submit_evidence_and_see_what_a_merchant_submitted(desk):
    """Submitting is the merchant's act: an analyst and a support agent are refused; staff read the list.

    出すのは、加盟店の行為: アナリストとサポート担当は断られる。アナリストは、一覧を読める。
    """
    db, dispute_id, inbox = desk
    content = as_pdf(delivery_proof(dispute_id), "Proof of delivery")
    for person in (ANALYST_1, SUPPORT):
        with pytest.raises(AccessDenied) as denied:
            uploads.submit(db.app, db.access, person, dispute_id, "delivery_proof", content, inbox)
        assert "role required" in denied.value.reason
    uploads.submit(db.app, db.access, MERCHANT_A_USER, dispute_id, "delivery_proof", content, inbox)
    db.app.commit()

    assert len(uploads.uploads_of(db.app, db.access, ANALYST_1, dispute_id)) == 1
    assert uploads.uploads_of(db.app, db.access, SUPPORT, dispute_id) == []


def test_a_file_is_judged_by_its_content_and_not_by_what_it_is_called(desk, audit_of):
    """A program, a web page, an empty file, a file over the limit and an unknown kind are refused.

    Each refusal is an audit row with the reason, and nothing reaches the inbox.

    プログラム、Web ページ、空のファイル、上限を超えるファイル、知らない種類の証拠は、断る。
    どの断りも、理由つきの監査ログの行になる。受け取り箱には、何も届かない。
    """
    db, dispute_id, inbox = desk
    pdf = as_pdf(delivery_proof(dispute_id), "Proof of delivery")

    def submit(content: bytes, declared: str = "delivery_proof") -> str:
        """Submit and return the refusal. / 出して、断りの文を返す。"""
        return refused(
            lambda: uploads.submit(db.app, db.access, MERCHANT_A_USER, dispute_id, declared, content, inbox)
        )

    assert "none of them" in submit(b"MZ\x90\x00 a program that was renamed to invoice.pdf")
    assert "none of them" in submit(b"<html><script>alert(1)</script></html>")
    assert "empty" in submit(b"")
    assert "larger than 5 MB" in submit(b"%PDF-" + b"0" * uploads.MAX_BYTES)
    assert "Choose what the file is" in submit(pdf, "anything_else")
    assert (
        uploads.format_of(b"\x89PNG\r\n\x1a\n....") == "png"
        and uploads.format_of(b"\xff\xd8\xff\xe0") == "jpeg"
    )

    reasons = [row[3]["why"] for row in audit_of(MERCHANT_A_USER, "evidence_submitted")[-5:]]
    assert all(row[1] == "denied" for row in audit_of(MERCHANT_A_USER, "evidence_submitted")[-5:])
    assert "empty" in reasons[2] and not inbox.exists()
    assert db.owner.execute("SELECT count(*) FROM evidence_uploads").fetchone()[0] == 0


def test_the_same_file_is_taken_once_and_a_dispute_takes_ten_files_an_hour(desk):
    """A second copy of a file is refused; so is the eleventh file within the hour, and any file once closed.

    同じファイルの2つめは断る。1時間のうちの11個めも、閉じた異議へのファイルも断る。
    """
    db, dispute_id, inbox = desk

    def submit(number: int) -> dict:
        """Submit a file that differs by one number. / 数字が1つだけ違うファイルを出す。"""
        content = b"%PDF-1.4 file number " + str(number).encode()
        taken = uploads.submit(
            db.app, db.access, MERCHANT_A_USER, dispute_id, "merchant_notes", content, inbox
        )
        db.app.commit()
        return taken

    submit(1)
    assert "already submitted" in refused(lambda: submit(1))
    for number in range(2, uploads.MAX_PER_HOUR + 1):
        submit(number)
    assert "files an hour" in refused(lambda: submit(99))
    db.owner.execute("UPDATE evidence_uploads SET received_at = now() - interval '2 hours'")
    db.owner.execute("UPDATE disputes SET status = 'responded' WHERE dispute_id = %s", (dispute_id,))
    db.owner.commit()
    try:
        assert "no longer open" in refused(lambda: submit(100))
    finally:
        db.owner.execute("UPDATE disputes SET status = 'open' WHERE dispute_id = %s", (dispute_id,))
        db.owner.commit()
    assert len(list(inbox.iterdir())) == uploads.MAX_PER_HOUR


def take_in(db, inbox) -> dict:
    """Run the intake the way its command does, without the name model and the vector index.

    取り込みの処理を、そのコマンドと同じように動かす。氏名のモデルと、ベクトルの索引は使わない。
    """
    return dict(intake.take_in(db.owner, inbox, Tokenizer(TOKEN_KEY), VAULT_KEY))


def test_intake_turns_a_submitted_pdf_into_protected_evidence_and_deletes_the_file(desk, audit_of):
    """After the intake the dispute has its proof of delivery, as protected text; the clear file is gone.

    The customer's name, email address and phone number are in the PDF. None of them is in the
    stored document, its chunks or the upload's row; the document is found by keyword search at once.

    取り込みのあと、その異議には配達の証明がある。文章は保護されている。平文のファイルは、もうない。
    PDF には、顧客の氏名・メールアドレス・電話番号が入っている。保存された文書にも、そのチャンクにも、
    受付の行にも、どれも入っていない。文書は、キーワード検索ですぐ見つかる。
    """
    db, dispute_id, inbox = desk
    missing_before = assemble(db.app, dispute_id).missing
    db.app.rollback()
    content = as_pdf(delivery_proof(dispute_id), "Proof of delivery")
    taken = uploads.submit(db.app, db.access, MERCHANT_A_USER, dispute_id, "delivery_proof", content, inbox)
    db.app.commit()

    counts = take_in(db, inbox)

    body, extraction, declared = db.owner.execute(
        "SELECT body, extraction, declared_type FROM documents "
        "WHERE dispute_id = %s AND doc_id LIKE 'evidence:UP-%%'",
        (dispute_id,),
    ).fetchone()
    chunks = " ".join(
        row[0] for row in db.owner.execute("SELECT text FROM chunks WHERE doc_id LIKE 'evidence:UP-%'")
    )
    row = db.owner.execute("SELECT status, detail, finished_at IS NOT NULL FROM evidence_uploads").fetchone()
    pack = assemble(db.app, dispute_id)
    db.app.rollback()
    assert counts == {"added": 1} and row == ("added", "", True)
    assert (extraction, declared) == ("pdf", "delivery_proof")
    assert "delivery_proof" in missing_before and "delivery_proof" not in pack.missing
    assert "Proof of delivery" in body and "signed for on 21 November 2026" in chunks
    for clear in (CUSTOMER, "Raghunathan", EMAIL, PHONE, "98450"):
        assert clear not in body and clear not in chunks
    assert not remaining_shapes(body) and list(inbox.iterdir()) == []
    last = audit_of(intake.ACTOR)[-1]
    assert last[:3] == ("evidence_added", "done", f"dispute:{dispute_id}")
    assert last[3]["upload_id"] == taken["upload_id"]


def test_intake_rejects_what_it_cannot_read_and_keeps_no_file(desk, audit_of):
    """A broken PDF, one with too many pages and a lost file are rejected; a good file beside them is added.

    Every clear file is deleted, whatever its outcome, and the merchant is told why in words that
    hold nothing of the file.

    壊れた PDF、ページの多すぎる PDF、なくなったファイルは、却下する。その横の正しいファイルは追加する。
    平文のファイルは、結果がどうであっても、すべて消す。加盟店には、ファイルの中身を含まない言葉で、理由を伝える。
    """
    db, dispute_id, inbox = desk
    long_pdf = as_pdf([("title", "Customer account record")] + [("para", "line " * 900)] * 40, "Long")
    files = {
        "order_confirmation": b"%PDF-1.4 this is not really a PDF",
        "customer_history": long_pdf,
        "merchant_notes": as_pdf([("title", "Merchant support notes"), ("para", "Called twice.")], "Notes"),
        "delivery_proof": as_pdf(delivery_proof(dispute_id), "Proof of delivery"),
    }
    taken = {}
    for declared, content in files.items():
        taken[declared] = uploads.submit(
            db.app, db.access, MERCHANT_A_USER, dispute_id, declared, content, inbox
        )
    db.app.commit()
    (inbox / f"{taken['merchant_notes']['upload_id']}.pdf").unlink()

    counts = take_in(db, inbox)

    outcome = dict(db.owner.execute("SELECT declared_type, status || ': ' || detail FROM evidence_uploads"))
    assert counts == {"added": 1, "rejected": 3}
    assert outcome["delivery_proof"] == "added: "
    assert outcome["order_confirmation"] == f"rejected: {intake.NOT_READ}"
    assert outcome["customer_history"] == f"rejected: {intake.TOO_LONG}"
    assert outcome["merchant_notes"] == f"rejected: {intake.NOT_FOUND}"
    assert list(inbox.iterdir()) == []
    rejected = [row for row in audit_of(intake.ACTOR) if row[0] == "evidence_rejected"][-3:]
    assert {row[1] for row in rejected} == {"denied"}
    assert take_in(db, inbox) == {}


@pytest.mark.skipif(not ocr_available(), reason="Tesseract is not installed")
def test_intake_reads_a_scanned_image_and_protects_what_ocr_found(desk):
    """A scan goes through OCR and the strict protection: the document is added without the customer's data.

    スキャン画像は、OCR と、厳しいほうの保護を通る: 文書は、顧客のデータを含まずに追加される。
    """
    db, dispute_id, inbox = desk
    scan, _ = as_scan(delivery_proof(dispute_id), np.random.default_rng(7))
    uploads.submit(db.app, db.access, MERCHANT_A_USER, dispute_id, "delivery_proof", scan, inbox)
    db.app.commit()

    counts = take_in(db, inbox)

    body, extraction, kind = db.owner.execute(
        "SELECT body, extraction, format FROM documents WHERE doc_id LIKE 'evidence:UP-%'"
    ).fetchone()
    assert counts == {"added": 1} and (extraction, kind) == ("ocr", "image")
    assert "delivery" in body.lower()
    for clear in ("Raghunathan", "meenakshi.raghunathan", "98450"):
        assert clear not in body
    assert not remaining_shapes(body) and list(inbox.iterdir()) == []


def test_the_application_role_cannot_change_an_upload(desk):
    """Only the intake writes the outcome: the application role may add and read uploads, not change them.

    結果を書くのは、取り込みの処理だけ: アプリ用の役割は、受付を足して読めるが、変えられない。
    """
    db, dispute_id, inbox = desk
    uploads.submit(db.app, db.access, MERCHANT_A_USER, dispute_id, "merchant_notes", b"%PDF-1.4 notes", inbox)
    db.app.commit()

    for statement in ("UPDATE evidence_uploads SET status = 'added'", "DELETE FROM evidence_uploads"):
        with pytest.raises(psycopg.errors.InsufficientPrivilege):
            db.app.execute(statement)
        db.app.rollback()
