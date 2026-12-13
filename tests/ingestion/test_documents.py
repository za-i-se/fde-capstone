"""Documents that must be read before they can be protected: PDFs and scanned images.

保護する前に、まず読み取らなければならない文書: PDF とスキャン画像。
"""

import difflib
import json
import shutil

import pandas as pd
import pytest

from datagen.policies import make_policies
from riskcopilot.ingestion import readers
from riskcopilot.ingestion.documents import image_text, ocr_available, pdf_text
from riskcopilot.ingestion.readers import EvidenceReader, PolicyReader
from riskcopilot.ingestion.runner import SOURCES, ingest_source
from riskcopilot.protection import Kind, Protector, Span, TextProtector, Tokenizer

TOKEN_KEY = b"test-token-key-0123456789abcdef-0123456789"
VAULT_KEY = bytes(range(32))
BY_NAME = {source.name: source for source in SOURCES}
needs_ocr = pytest.mark.skipif(not ocr_available(), reason="Tesseract is not installed")


def squeeze(text: str) -> str:
    """A text with every run of white space as one space, for comparing layouts that differ in spacing.

    空白の連続を1つの空白にした文章。空白の入り方だけが違う文章を比べるのに使う。
    """
    return " ".join(text.split())


def ingest(connection, data, names):
    """Ingest the named sources in their usual order, without a name model; reports by name.

    名前で指定したソースを、いつもの順番で、氏名のモデルなしで取り込む。名前ごとの結果を返す。
    """
    tokenizer = Tokenizer(TOKEN_KEY)
    return {
        source.name: ingest_source(connection, source, data, tokenizer, VAULT_KEY, None)
        for source in SOURCES
        if source.name in names
    }


@pytest.fixture(scope="module")
def printed(out):
    """The words printed in every evidence file, by file name.

    証拠の各ファイルに印刷した言葉を、ファイル名をキーにして返す。
    """
    lines = (out / "labels" / "evidence_text.jsonl").read_text(encoding="utf-8").splitlines()
    return {record["file_name"]: record["text"] for record in map(json.loads, lines)}


def test_pdf_text_is_exactly_what_was_printed_with_labels_restored(out, printed):
    """For every evidence PDF the extracted text equals the printed text, "label: value" included.

    証拠の PDF はどれも、取り出した文章が印刷した文章と一致する。「ラベル: 値」の形も含めて。
    """
    files = sorted((out / "evidence").glob("*.pdf"))

    assert len(files) > 20
    for file in files:
        assert squeeze(pdf_text(file)) == squeeze(printed[file.name])
    assert any("Customer: " in pdf_text(file) for file in files)


def test_policy_pdf_gives_back_the_manuscript(out):
    """A policy read from its PDF has the same words as the manuscript it was rendered from.

    PDF から読んだポリシーは、そのもとになった原稿と同じ言葉になる。
    """
    for policy in make_policies():
        extracted = pdf_text(out / "policies" / policy["file_name"])

        assert squeeze(extracted) == squeeze(policy["text"])


@needs_ocr
def test_scanned_images_are_read_mostly_but_not_perfectly(out, printed):
    """Tesseract reads the tilted, noisy scans well on the whole, and never exactly.

    Half of them reach a similarity of 0.95 to what was printed; the worst stays above 0.8. The
    errors sit in long identifiers, which is why OCR text is protected in strict mode.

    Tesseract は、傾いてノイズののったスキャンを、全体としてはよく読む。ただし、完全には読めない。

    半分は印刷した文章との一致度が 0.95 に届き、いちばん悪いものでも 0.8 を上回る。間違いは
    長い識別子に集まる。OCR の文章を strict で保護するのは、このため。
    """
    scans = sorted((out / "evidence").glob("*.jpg"))

    assert scans
    ratios = [
        difflib.SequenceMatcher(None, squeeze(image_text(scan)), squeeze(printed[scan.name])).ratio()
        for scan in scans
    ]

    assert min(ratios) >= 0.8
    assert sorted(ratios)[len(ratios) // 2] >= 0.95


def test_evidence_record_carries_the_names_found_anywhere_in_its_pack(out, printed):
    """A support note gets the customer's name from the order confirmation of the same dispute.

    サポートのメモは、同じ異議の注文確認から、顧客の氏名を受け取る。
    """
    uploads = pd.read_csv(out / "evidence" / "uploads.csv", dtype=str)
    reader = EvidenceReader()
    items = dict(reader.items(out / "evidence"))
    by_type = uploads.groupby("dispute_id")["declared_type"].agg(set)
    dispute = next(d for d, types in by_type.items() if {"order_confirmation", "merchant_notes"} <= types)
    rows = [item for item in items.values() if item["dispute_id"] == dispute]
    note = reader.parse(next(row for row in rows if row["declared_type"] == "merchant_notes"))
    confirmation = next(row for row in rows if row["declared_type"] == "order_confirmation")
    customer = printed[confirmation["file_name"]].split("Customer: ")[1].split("\n")[0]

    assert customer in note["names_in_pack"]
    assert note["dispute_id"] == dispute
    assert note["format"] in ("pdf", "image")
    assert ("body" in note) != ("body_from_ocr" in note)


def test_known_values_are_used_and_not_stored(tokenizer_and_vault):
    """A "known" field only helps to find its values in the text; the field itself is not kept.

    「known」の項目は、その値を文章の中で探すのに使うだけ。項目そのものは残さない。
    """
    tokenizer, vault = tokenizer_and_vault
    protector = Protector(tokenizer, vault, TextProtector(tokenizer, vault))
    record = {
        "evidence_id": "EV-1",
        "dispute_id": "CB-1",
        "body": "- 16 Nov (Farhan): Customer Yashvi Contractor called and asked for a refund.",
        "names_in_pack": ["Yashvi Contractor"],
    }
    result = protector.protect("evidence", record)

    assert "names_in_pack" not in result.fields
    assert result.fields["body"] == (
        f"- 16 Nov (Farhan): Customer {tokenizer.token(Kind.NAME, 'Yashvi Contractor')} "
        "called and asked for a refund."
    )


@pytest.mark.parametrize(
    ("damaged", "kept"),
    [
        ("device @509effd7e65eb5d546926e 1959f9774, IP", "device @"),
        ("Account: viraj.kohli87351 @mail.example", "Account: "),
        ("IP address 100.67.1 77.164.", "IP address "),
        ("| 100.65,101.66 | 5049c9bc674263b8a162f4d5b6aesab1", "| "),
    ],
)
def test_damaged_values_are_removed_from_ocr_text(tokenizer_and_vault, damaged, kept):
    """In text from OCR, a value that a misread character or a stray space has damaged is removed.

    No pattern recognises the damaged value any more, but it would still give the original away.

    OCR の文章では、読み間違いや紛れ込んだ空白で壊れた値を、取り除く。

    壊れた値は、もうどのパターンにも合わない。しかし、そのまま残すと元の値が分かってしまう。
    """
    tokenizer, vault = tokenizer_and_vault
    result = TextProtector(tokenizer, vault)(damaged, strict=True)
    strict = result.text

    assert strict.startswith(kept)
    assert "[unreadable value removed]" in strict
    assert not any(piece in strict for piece in ("509eff", "kohli", "1 77", "101.66", "5049c9"))
    assert [e.kind for e in result.events] == ["unreadable_values_removed"]
    assert int(result.events[0].detail) == strict.count("[unreadable value removed]")


def test_strict_mode_keeps_dates_amounts_and_our_own_record_ids(tokenizer_and_vault):
    """What strict mode must not remove: dates, amounts and the IDs that link a document to its records.

    The same damaged text arriving as ordinary text is left alone: there, a long number is
    usually a harmless ID, and nothing says the characters are wrong.

    strict でも取り除いてはいけないもの: 日付、金額、文書をレコードに結びつける ID。

    同じ壊れた文章がふつうの文章として届いた場合は、手を付けない。そこでは長い数字はたいてい
    害のない ID で、文字が間違っていると言えるものがない。
    """
    tokenizer, vault = tokenizer_and_vault
    protect = TextProtector(tokenizer, vault)
    safe = (
        "Order number: ORD-4891991\nOrder date: 03 Nov 2026 11:51 UTC\nPayment reference: T-0004341\n"
        "Amount charged: Rs. 1,250,444.59\nTracking number: TRK7787321375\nKeer Ltd (merchant ID M-20196)"
    )
    damaged = "device @509effd7e65eb5d546926e 1959f9774"

    assert protect(safe, strict=True).text == safe
    assert protect(damaged).text == damaged


class LineCrossingDetector:
    """A detector that reports one span running from the end of a line into the next line.

    ある行の終わりから次の行にまたがる範囲を1つ報告する、検出の部品の代役。
    """

    def detect(self, text: str) -> list[Span]:
        """The span "Tiruvottiyur<line break>Order", as a language model sometimes reports it.

        "Tiruvottiyur<改行>Order" の範囲。言語モデルがときどき報告する形。
        """
        start = text.index("Tiruvottiyur")
        return [Span(start, text.index("Order") + len("Order"), Kind.NAME)]


def test_name_that_would_cross_a_line_break_is_ignored(tokenizer_and_vault):
    """A "name" that spans two lines is a mistake of the model and must not eat the next label.

    2行にまたがる「氏名」はモデルの間違いで、次の行のラベルを巻き込んではならない。
    """
    tokenizer, vault = tokenizer_and_vault
    text = "Keer Ltd (merchant ID M-20196), Tiruvottiyur\nOrder number: ORD-4891991"

    assert TextProtector(tokenizer, vault, LineCrossingDetector())(text).text == text


@pytest.fixture
def tokenizer_and_vault():
    """A tokenizer and an in-memory vault with the fixed test keys.

    テスト用の固定の鍵を持つ、トークンを作る部品とメモリ上の保管庫。
    """
    from riskcopilot.protection import InMemoryVault

    return Tokenizer(TOKEN_KEY), InMemoryVault(VAULT_KEY)


def test_evidence_and_policies_arrive_linked_and_without_any_customer_value(connection, out):
    """All evidence files and policies are stored; no evidence body shows its customer or a planted value.

    The check uses the account holder of every dispute, not only the planted customers.

    証拠のファイルとポリシーがすべて保存される。証拠の本文には、その顧客も、仕込んだ値も出てこない。

    検査には、仕込んだ顧客だけでなく、すべての異議の口座の名義を使う。
    """
    counts = json.loads((out / "manifest.json").read_text())["counts"]
    canaries = [c["value"] for c in json.loads((out / "canaries.json").read_text())]
    holders = dict(
        pd.read_csv(out / "chargebacks_network_a.csv", dtype=str)[
            ["dispute_id", "account_holder_name"]
        ].values
    )
    reports = ingest(
        connection,
        out,
        {"merchants", "chargebacks_network_a", "chargebacks_network_b", "evidence", "policies"},
    )
    evidence = connection.execute(
        "SELECT dispute_id, body, extraction, declared_type FROM documents WHERE kind = 'evidence'"
    ).fetchall()
    stored = "\n".join(row[0] for row in connection.execute("SELECT t::text FROM documents t"))
    unlinked = connection.execute(
        "SELECT count(*) FROM documents d WHERE kind = 'evidence' "
        "AND NOT EXISTS (SELECT 1 FROM disputes x WHERE x.dispute_id = d.dispute_id)"
    ).fetchone()[0]
    expected_images = "ocr" if ocr_available() else "unreadable"

    marked = connection.execute(
        "SELECT count(*) FROM documents WHERE body LIKE '%[unreadable value removed]%'"
    ).fetchone()[0]
    to_review = connection.execute(
        "SELECT record_ref, detail FROM security_events WHERE kind = 'unreadable_values_removed'"
    ).fetchall()

    assert reports["evidence"].inserted == counts["evidence_files"] == len(evidence)
    assert len(to_review) == marked
    assert all(ref.startswith("evidence:EV-") and int(detail) > 0 for ref, detail in to_review)
    assert reports["policies"].inserted == counts["policies"]
    assert reports["evidence"].rejected == 0
    assert unlinked == 0
    assert {extraction for _, _, extraction, _ in evidence} == {"pdf", expected_images}
    assert [value for value in canaries if value in stored] == []
    for dispute_id, body, _, _ in evidence:
        holder = holders.get(dispute_id)
        if holder:
            assert holder not in body
            assert not any(word in body.split() for word in holder.split() if len(word) >= 4)
    assert "NAM_" in stored


def test_policy_text_is_stored_as_written(connection, out):
    """Policies are not run through the name model, so their text is stored word for word.

    ポリシーには氏名のモデルをかけないので、文章は一語一句そのまま保存される。
    """
    ingest(connection, out, {"policies"})
    stored = dict(
        connection.execute("SELECT source_id, body FROM documents WHERE kind = 'policy'").fetchall()
    )

    for policy in make_policies():
        assert squeeze(stored[policy["policy_id"]]) == squeeze(policy["text"])
    assert connection.execute("SELECT DISTINCT extraction FROM documents").fetchall() == [("pdf",)]


def test_image_without_ocr_is_registered_with_no_content(connection, out, monkeypatch):
    """When no OCR is available, an image is listed as unreadable and nothing of it is stored.

    OCR が使えないとき、画像は「読めない」として一覧に載り、その中身は何も保存されない。
    """
    monkeypatch.setattr(readers, "image_text", lambda path: None)
    ingest(connection, out, {"evidence"})
    images = connection.execute(
        "SELECT body, extraction FROM documents WHERE kind = 'evidence' AND format = 'image'"
    ).fetchall()

    assert images
    assert set(images) == {("[image not read: OCR is not available]", "unreadable")}


def test_broken_pdf_rejects_only_itself(connection, out, tmp_path):
    """One file that cannot be read is rejected; the other documents of its pack are still stored.

    読めないファイルが1つあっても、落ちるのはそのファイルだけ。同じ異議のほかの文書は保存される。
    """
    data = tmp_path / "data"
    shutil.copytree(out, data)
    uploads = pd.read_csv(data / "evidence" / "uploads.csv", dtype=str)
    sizes = uploads.groupby("dispute_id")["file_name"].transform("count")
    victim = uploads[(sizes > 1) & uploads["file_name"].str.endswith(".pdf")].iloc[0]
    (data / "evidence" / victim["file_name"]).write_bytes(b"%PDF-1.4 this is not a real PDF")

    report = ingest(connection, data, {"evidence"})["evidence"]
    kept = connection.execute(
        "SELECT count(*) FROM documents WHERE dispute_id = %s", (victim["dispute_id"],)
    ).fetchone()[0]
    rejected = connection.execute("SELECT error_kind FROM rejected_records").fetchall()

    assert report.rejected == 1
    assert rejected == [("ValueError",)]
    assert kept == (uploads["dispute_id"] == victim["dispute_id"]).sum() - 1


def test_policy_reader_returns_the_register_fields_and_the_text(out):
    """A policy record has the fields of the register plus the text of the PDF.

    ポリシーのレコードには、一覧の項目と、PDF の文章が入る。
    """
    reader = PolicyReader()
    position, item = next(reader.items(out / "policies"))
    record = reader.parse(item)

    assert position == 2
    assert record["policy_id"] == "POL-001"
    assert record["body"].startswith(record["title"])
    assert "folder" not in record
