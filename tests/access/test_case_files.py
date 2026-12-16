"""Files an analyst attaches to a case: who may, what is taken, and that only protected text is kept.

ケースにアナリストが付けるファイル: 誰が付けられるか、何を受け取るか、保護した文章だけが残ること。
"""

import stat

import pytest

from datagen.render import as_pdf
from riskcopilot.access import case_files
from riskcopilot.access.control import AccessDenied
from riskcopilot.access.uploads import UploadRejected
from riskcopilot.db.vault_pg import PostgresVault
from riskcopilot.ingestion import intake
from riskcopilot.protection import Tokenizer
from riskcopilot.protection.text import CARD_NUMBER, is_luhn_valid, remaining_shapes
from tests.access.conftest import ANALYST_1, MERCHANT_A_USER, SUPPORT
from tests.conftest import TOKEN_KEY, VAULT_KEY
from tests.inspection.test_inspection import pan

ACCOUNT = "50100012345678"


@pytest.fixture
def desk(db, tmp_path):
    """An open case whose customer has a name and an email in the vault, an inbox, and a clean slate after.

    Out: (the world, the case, the customer's clear name and email, the inbox).

    顧客の氏名とメールが保管庫にある、開いているケース。受け取り箱。終わったら、元に戻す。
    出力:（舞台、ケース、顧客の平文の氏名とメール、受け取り箱）。
    """
    case_id, name_token, email_token = db.owner.execute(
        "SELECT c.case_id, t.name_token, t.email_token FROM cases c JOIN transactions t USING (customer_ref) "
        "WHERE c.status = 'open' AND t.name_token IS NOT NULL AND t.email_token IS NOT NULL "
        "ORDER BY c.case_id LIMIT 1"
    ).fetchone()
    vault = PostgresVault(db.owner, VAULT_KEY)
    name, email = vault.reveal(name_token), vault.reveal(email_token)
    db.owner.rollback()
    yield db, case_id, name, email, tmp_path / "inbox"
    db.app.rollback()
    db.owner.rollback()
    db.owner.execute("DELETE FROM case_files")
    db.owner.commit()


def bank_letter(name: str, email: str) -> bytes:
    """A bank's answer that names the customer without a label and shows a card, its CVV and an account.

    The card number is made here, at run time: no card-like number is written in the repository.

    ラベルなしで顧客を名指しし、カード・その CVV・口座を写した銀行の回答。
    カード番号は、ここで実行時に作る: リポジトリには、カードに見える番号を書かない。
    """
    return as_pdf(
        [
            ("title", "Response from the issuing bank"),
            ("para", f"We confirm that {name} reported the payment. Reply to {email} for any question."),
            ("para", f"The card {pan('457173')} with CVV: 731 was blocked; account {ACCOUNT} was credited."),
            ("para", "The cardholder says the purchase was not made by them on 21 November 2026."),
        ],
        "Response from the issuing bank",
    )


def test_an_attached_file_keeps_only_its_protected_text_and_the_file_is_deleted(desk, audit_of):
    """The analyst's file is taken unopened; the intake keeps its text with tokens and deletes the file.

    Neither the customer's name nor their email is in the text although no label points at them:
    the intake looks for the case's own customer. No card number, no CVV and no account number is
    kept; a support agent cannot read the text.

    アナリストのファイルは、開かずに受け取る。取り込みは、トークンにした文章を残し、ファイルを消す。
    ラベルがなくても、顧客の氏名もメールも、文章に残らない: 取り込みが、そのケースの顧客自身を探すため。
    カード番号・CVV・口座番号は残らない。サポート担当は、その文章を読めない。
    """
    db, case_id, name, email, inbox = desk
    taken = case_files.attach(
        db.app, db.access, ANALYST_1, case_id, "bank_response", bank_letter(name, email), inbox
    )
    db.app.commit()
    waiting = [(path.name, stat.S_IMODE(path.stat().st_mode)) for path in inbox.iterdir()]

    counts = intake.take_in_case_files(db.owner, inbox, Tokenizer(TOKEN_KEY), VAULT_KEY)
    files = case_files.files_of(db.app, db.access, ANALYST_1, case_id)
    db.app.rollback()
    body = files[0]["body"]

    assert taken["status"] == "received" and waiting == [(f"case-{taken['file_id']}.pdf", 0o600)]
    assert counts == {"added": 1} and list(inbox.iterdir()) == []
    assert (files[0]["status"], files[0]["extraction"], files[0]["file_id"]) == (
        "added",
        "pdf",
        taken["file_id"],
    )
    assert "Response from the issuing bank" in body and "not made by them on 21 November 2026" in body
    for clear in (name, name.split()[-1], email, ACCOUNT, pan("457173"), "731"):
        assert clear not in body
    assert not remaining_shapes(body)
    assert not [m for m in CARD_NUMBER.finditer(body) if is_luhn_valid(m.group())]
    assert audit_of(intake.ACTOR)[-1][:3] == ("case_file_added", "done", f"case:{case_id}")
    assert audit_of(ANALYST_1, case_files.ACTION)[-1][:2] == (case_files.ACTION, "done")
    with pytest.raises(AccessDenied):
        case_files.files_of(db.app, db.access, SUPPORT, case_id)


def test_who_may_attach_and_which_files_are_refused_with_a_reason(desk, audit_of):
    """Only those who write notes attach; a web page, an active PDF, a wrong kind and a repeat are refused.

    メモを書ける人だけが付けられる。Web ページ、動く PDF、知らない種類、同じファイルの2回目は、
    理由つきで断る。
    """
    db, case_id, name, email, inbox = desk
    plain = as_pdf(
        [("title", "Merchant letter"), ("para", "The order was shipped on time.")], "Merchant letter"
    )
    active = (
        b"%PDF-1.4\n1 0 obj << /Type /Catalog /OpenAction << /S /JavaScript /JS (app.alert(1)) >> >> "
        b"endobj\n%%EOF"
    )

    def attempt(person: str, kind: str, content: bytes) -> str:
        """Attach as a person and return the refusal (empty when it was taken).

        付けてみて、断りの文を返す（受け取られたら空）。
        """
        try:
            case_files.attach(db.app, db.access, person, case_id, kind, content, inbox)
            db.app.commit()
            return ""
        except UploadRejected as refusal:
            return refusal.reason

    for person in (SUPPORT, MERCHANT_A_USER):
        with pytest.raises(AccessDenied):
            attempt(person, "other", plain)
        db.app.rollback()
    web_page = attempt(ANALYST_1, "other", b"<html><script>alert(1)</script></html>")
    scripted = attempt(ANALYST_1, "other", active)
    unknown_kind = attempt(ANALYST_1, "passport", plain)
    first, again = attempt(ANALYST_1, "merchant_correspondence", plain), attempt(ANALYST_1, "other", plain)

    assert "Only PDF, PNG and JPEG" in web_page
    assert "scripts, forms or embedded files" in scripted
    assert unknown_kind.startswith("Choose what the file is")
    assert (first, again) == ("", "This file is already attached to this case.")
    assert len(list(inbox.iterdir())) == 1
    assert [row[1] for row in audit_of(ANALYST_1, case_files.ACTION)[-5:]] == [
        "denied",
        "denied",
        "denied",
        "done",
        "denied",
    ]


def test_a_file_the_intake_cannot_read_is_rejected_and_not_kept(desk):
    """A file that only starts like a PDF is rejected with a sentence for the person, and deleted.

    PDF のように始まるだけのファイルは、本人に見せる文を付けて却下し、消す。
    """
    db, case_id, name, email, inbox = desk
    case_files.attach(
        db.app, db.access, ANALYST_1, case_id, "screenshot", b"%PDF-1.4\nnot really a pdf", inbox
    )
    db.app.commit()

    counts = intake.take_in_case_files(db.owner, inbox, Tokenizer(TOKEN_KEY), VAULT_KEY)
    files = case_files.files_of(db.app, db.access, ANALYST_1, case_id)
    db.app.rollback()

    assert counts == {"rejected": 1} and list(inbox.iterdir()) == []
    assert (files[0]["status"], files[0]["body"], files[0]["detail"]) == ("rejected", None, intake.NOT_READ)
