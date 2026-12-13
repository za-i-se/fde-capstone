"""Cutting documents into chunks: pure functions, no database and no model.

文書をチャンクに切る部分のテスト: 純粋な関数だけ。データベースもモデルも使わない。
"""

import re
from pathlib import Path

from riskcopilot.ingestion.documents import pdf_text
from riskcopilot.retrieval.chunking import (
    CASE_WORK,
    MAX_CHARS,
    STAFF,
    chunks_of,
    for_embedding,
    policy_sections,
    split_text,
)

POLICY = "\n".join(
    [
        "Card Data Handling",
        "Policy ID: POL-007",
        "Version: 5.1",
        "Effective from: 2026-11-01",
        "Owner: Information Security",
        "Applies to: All systems and staff",
        "Card numbers",
        "A full card number is replaced by a token at the point where data enters our systems.",
        "Limits",
        "Category | Days",
        "fraud | 10",
        "- A list item is not a heading",
        "Expiry dates",
        "An expiry date is not needed for a risk decision.",
    ]
)


def document(**changes):
    """A row of the documents table for a test, with the given fields changed.

    テスト用の、documents の表の1行。指定した項目だけ変える。
    """
    row = {
        "doc_id": "complaint:CMP-1",
        "kind": "complaint",
        "subject": "Parcel not delivered",
        "body": "My parcel never arrived.",
        "dispute_id": None,
        "merchant_id": None,
        "declared_type": None,
        "extraction": "direct",
    }
    return row | changes


def test_policy_is_cut_at_its_headings():
    """Headings start sections; table rows and list items stay inside the section they belong to.

    見出しで節が始まる。表の行と箇条書きは、属している節の中に残る。
    """
    sections = policy_sections(POLICY)

    assert [heading for heading, _ in sections] == [
        "About this policy", "Card numbers", "Limits", "Expiry dates",
    ]  # fmt: skip
    assert sections[0][1].startswith("Policy ID: POL-007")
    assert sections[2][1] == "Category | Days\nfraud | 10\n- A list item is not a heading"


def test_sections_of_every_generated_policy_match_its_manuscript(out):
    """For all 20 policies, the sections found in the PDF text are the headings of the manuscript.

    20 本すべてのポリシーで、PDF の文章から見つけた節が、原稿の見出しと同じになる。
    """
    manuscripts = sorted(Path("datagen/policies").glob("POL-*.md"))
    assert len(manuscripts) == 20
    for manuscript in manuscripts:
        headings = [
            line[3:].strip()
            for line in manuscript.read_text(encoding="utf-8").splitlines()
            if line[:3] == "## "
        ]
        body = pdf_text(out / "policies" / f"{manuscript.stem}.pdf")

        assert [heading for heading, _ in policy_sections(body)] == ["About this policy", *headings]


def test_policy_chunks_can_be_cited_by_section():
    """A policy chunk carries the policy's title, its section, an ID to cite, and the staff audience.

    The header is position 0 and is not made into a chunk, so the first section is "#1".

    ポリシーのチャンクは、ポリシーの題名、節の名前、出典にできる ID を持ち、見てよい範囲は「社員全員」。

    ヘッダーは位置 0 で、チャンクにしない。だから、最初の節は "#1" になる。
    """
    chunks = chunks_of(
        document(doc_id="policy:POL-007", kind="policy", subject="Card Data Handling", body=POLICY)
    )

    assert [chunk.chunk_id for chunk in chunks] == [f"policy:POL-007#{n}" for n in (1, 2, 3)]
    assert [chunk.section for chunk in chunks] == ["Card numbers", "Limits", "Expiry dates"]
    assert chunks[0].title == "Card Data Handling"
    assert chunks[0].text.startswith("A full card number")
    assert {chunk.audience for chunk in chunks} == {STAFF}


def test_short_document_is_one_chunk_for_case_work():
    """A short complaint stays whole, and only people doing case work may be shown it.

    短い苦情は、そのまま1つになる。見せてよいのは、ケースを担当する人だけ。
    """
    chunks = chunks_of(document())

    assert len(chunks) == 1
    assert chunks[0].text == "My parcel never arrived."
    assert chunks[0].title == "Parcel not delivered"
    assert chunks[0].audience == CASE_WORK


def test_evidence_chunk_keeps_its_dispute_and_type():
    """An evidence chunk can be filtered by dispute and is titled by its declared type.

    証拠のチャンクは、異議で絞り込める。題名は、申告された種類。
    """
    row = document(
        doc_id="evidence:EV-1", kind="evidence", subject=None, body="Proof of delivery\nCourier: X",
        dispute_id="CB-1", merchant_id="M-1", declared_type="delivery_proof", extraction="pdf",
    )  # fmt: skip
    (chunk,) = chunks_of(row)

    assert (chunk.dispute_id, chunk.merchant_id, chunk.declared_type) == ("CB-1", "M-1", "delivery_proof")
    assert chunk.title == "delivery proof"


def test_long_text_is_cut_at_paragraph_ends_and_nothing_is_lost():
    """Every piece fits the limit, pieces end where paragraphs end, and all words survive in order.

    どのかたまりも上限に収まり、段落の終わりで切れていて、すべての語が順番どおりに残る。
    """
    paragraphs = [
        f"Paragraph {n}. " + "The parcel did not arrive and nobody answered. " * 12 for n in range(5)
    ]
    text = "\n\n".join(paragraphs)

    pieces = split_text(text)

    assert len(pieces) > 1
    assert all(len(piece) <= MAX_CHARS for piece in pieces)
    assert all(piece.startswith("Paragraph") for piece in pieces)
    assert " ".join(pieces).split() == text.split()


def test_text_without_any_break_is_still_cut_to_the_limit():
    """A paragraph with no sentence end is cut at spaces; one endless word is cut by length.

    文の終わりのない段落は、空白で切る。切れ目のない長い語は、長さで切る。
    """
    words = split_text("word " * 600)
    endless = split_text("x" * 3000)

    assert all(len(piece) <= MAX_CHARS for piece in [*words, *endless])
    assert "".join(endless) == "x" * 3000
    assert len(" ".join(words).split()) == 600


def test_long_complaint_gives_several_chunks_in_order():
    """A long complaint becomes several chunks numbered from 0, each within the limit.

    長い苦情は、0 から番号の付いた、いくつかのチャンクになる。どれも上限に収まる。
    """
    chunks = chunks_of(document(body="\n\n".join(["I was charged twice for one order. " * 20] * 4)))

    assert [chunk.position for chunk in chunks] == list(range(len(chunks)))
    assert len(chunks) >= 2
    assert all(len(chunk.text) <= MAX_CHARS for chunk in chunks)


def test_document_without_text_gives_no_chunk():
    """An image that could not be read, and an empty body, are not indexed at all.

    読めなかった画像と、空の本文は、索引にまったく入れない。
    """
    assert chunks_of(document(extraction="unreadable", body="")) == []
    assert chunks_of(document(body="  \n ")) == []


def test_embedding_text_names_the_kind_of_a_token_and_never_the_token():
    """The model reads "[email]" in place of a token, so a vector cannot tell which address it was.

    モデルが読むのは、トークンの代わりの "[email]"。ベクトルからは、どのアドレスだったかは分からない。
    """
    text = for_embedding(
        "Refund", "", "Reply to EML_qgxcfr3mud4i3mgx or call PHN_tlmtewnqolrgvxii, NAM_cgsoffsq6iz3wimb"
    )

    assert text == "Refund\nReply to [email] or call [phone], [name]"
    assert not re.search(r"[A-Z]{2,3}_[a-z2-7]{16}", text)


def test_fingerprint_changes_exactly_when_the_chunk_changes():
    """The same chunk always has the same fingerprint; a different text or audience changes it.

    同じチャンクの指紋は、いつも同じ。文章や、見てよい範囲が変われば、指紋も変わる。
    """
    (first,) = chunks_of(document())
    (again,) = chunks_of(document())
    (other,) = chunks_of(document(body="My parcel arrived broken."))

    assert first.content_hash == again.content_hash
    assert first.content_hash != other.content_hash
