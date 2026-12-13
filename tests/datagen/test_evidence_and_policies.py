"""The merchant evidence and the policies of the small dataset, and the rendering helpers.

小さいデータセットの加盟店の証拠とポリシー、そして描画の部品を確かめる。
"""

import io
import json
import re

import numpy as np
import pandas as pd
import pypdf
import pytest
from PIL import Image

from datagen.config import GenConfig
from datagen.disputes import CATEGORIES
from datagen.entities import is_luhn_valid
from datagen.evidence import DOC_TYPES
from datagen.policies import MANUSCRIPTS, POLICY_VALUES, parse_manuscript
from datagen.render import SCAN_SIZE, as_pdf, as_scan, as_text

CFG = GenConfig.small()
BLOCKS = [
    ("title", "Receipt"),
    ("fields", [("Amount", "Rs. 5"), ("Paid by", "Card ending 4321")]),
    ("heading", "Items"),
    ("table", ["Item", "Price"], [["Tea", "Rs. 5"]]),
    ("list", ["first point", "second point"]),
    ("para", "Thank you & come again."),
]


def pdf_text(content: bytes) -> str:
    """The text a PDF reader extracts from a file, all pages joined.

    PDF を読むライブラリがファイルから取り出す文章（全ページをつなぐ）。
    """
    return "\n".join(page.extract_text() for page in pypdf.PdfReader(io.BytesIO(content)).pages)


@pytest.fixture(scope="module")
def uploads(out):
    """The list of uploads a merchant portal hands over, as a frame of strings.

    加盟店向けの画面が渡してくるアップロードの一覧を、文字列の表として読む。
    """
    return pd.read_csv(out / "evidence" / "uploads.csv", dtype=str, keep_default_na=False)


@pytest.fixture(scope="module")
def file_labels(out):
    """The ground truth of the evidence files as a frame of strings.

    証拠のファイルの正解ラベルを、文字列の表として読む。
    """
    return pd.read_csv(out / "labels" / "evidence_files.csv", dtype=str, keep_default_na=False)


@pytest.fixture(scope="module")
def printed(out):
    """The words printed in every evidence file, by file name.

    証拠の各ファイルに印刷した言葉を、ファイル名をキーにして返す。
    """
    lines = (out / "labels" / "evidence_text.jsonl").read_text(encoding="utf-8").splitlines()
    return {record["file_name"]: record["text"] for record in map(json.loads, lines)}


@pytest.fixture(scope="module")
def dispute_evidence(out):
    """The ground truth of every dispute's evidence as a frame of strings.

    異議ごとの証拠の正解を、文字列の表として読む。
    """
    return pd.read_csv(out / "labels" / "dispute_evidence.csv", dtype=str, keep_default_na=False)


def test_evidence_counts_match_the_configuration(out, uploads, file_labels):
    """The configured number of files exists on disk, the configured share of them as scans.

    設定した件数のファイルが実際にあり、そのうち設定した件数がスキャン画像になっている。
    """
    on_disk = {p.name for p in (out / "evidence").iterdir()} - {"uploads.csv"}

    assert len(on_disk) == CFG.n_evidence_files
    assert on_disk == set(uploads["file_name"]) == set(file_labels["file_name"])
    assert uploads["evidence_id"].is_unique
    assert (file_labels["format"] == "jpg").sum() == CFG.n_evidence_scans
    assert set(file_labels["doc_type"]) <= set(DOC_TYPES)


def test_uploads_list_points_to_real_disputes_and_carries_no_ground_truth(out, uploads):
    """Each upload belongs to a dispute in the network files, and the list shows no label.

    どのアップロードも、ネットワークのファイルにある異議のもので、一覧には正解ラベルが入っていない。
    """
    csv_ids = set(pd.read_csv(out / "chargebacks_network_a.csv", dtype=str)["dispute_id"])
    xml = (out / "chargebacks_network_b.xml").read_text(encoding="utf-8")

    assert list(uploads.columns) == [
        "evidence_id", "dispute_id", "merchant_id", "uploaded_at", "file_name", "declared_type",
    ]  # fmt: skip
    assert all(d in csv_ids or f"<CaseId>{d}</CaseId>" in xml for d in uploads["dispute_id"])


def test_every_printed_word_can_be_read_back_from_the_pdfs(out, file_labels, printed):
    """Text extraction finds every word that was printed in a PDF, unbroken.

    This matters for identifiers: a device fingerprint split by a line break would not be found.

    テキスト抽出で、PDF に印刷した言葉がすべて、切れずに見つかる。

    これは識別子にとって大事: 端末の指紋が改行で切れていたら、見つけられない。
    """
    for name in file_labels.loc[file_labels["format"] == "pdf", "file_name"]:
        extracted = pdf_text((out / "evidence" / name).read_bytes())
        words = [word.rstrip(":") for word in printed[name].split() if word not in ("|", "-")]

        assert [word for word in words if word not in extracted] == []


def test_scans_are_tilted_images_without_text(out, file_labels):
    """A scan is a JPEG of one page, turned by a small angle; it carries no text to extract.

    スキャンは1ページの JPEG で、小さな角度だけ回してある。取り出せる文字のデータは持たない。
    """
    scans = file_labels[file_labels["format"] == "jpg"]

    for row in scans.itertuples():
        image = Image.open(out / "evidence" / row.file_name)
        assert image.format == "JPEG"
        assert image.size == SCAN_SIZE
        assert 0.5 < abs(float(row.scan_angle)) < 2.5
    assert not scans["doc_type"].isin(["merchant_notes", "customer_history"]).any()


def test_dispute_evidence_labels_agree_with_the_files(file_labels, dispute_evidence, out):
    """The labels say exactly which documents exist, and `complete` means nothing required is missing.

    Some packs are incomplete on purpose, so that "the evidence is insufficient" can be tested.

    ラベルは、どの文書があるかを正しく示し、`complete` は必要なものが欠けていないことを意味する。

    一部はわざと不完全にしてある。「証拠が足りない」と言えるかをテストできるようにするため。
    """
    categories = pd.read_csv(out / "labels" / "disputes_labels.csv", dtype=str).set_index("dispute_id")
    on_file = file_labels.groupby("dispute_id")["doc_type"].agg(set).to_dict()
    packs = dispute_evidence[dispute_evidence["available_evidence"] != ""]

    assert len(dispute_evidence) == CFG.n_disputes
    assert set(packs["dispute_id"]) == set(on_file)
    for row in dispute_evidence.itertuples():
        required = set(CATEGORIES[categories.loc[row.dispute_id, "gt_category"]]["evidence"])
        have = on_file.get(row.dispute_id, set())
        assert set(filter(None, row.available_evidence.split(";"))) == have
        assert set(filter(None, row.missing_evidence.split(";"))) == required - have
        assert (row.complete == "True") == (required <= have)
    assert (packs["complete"] == "True").any()
    assert (packs["complete"] == "False").any()


def test_showcase_dispute_has_a_complete_pack_of_four_pdfs(file_labels, dispute_evidence):
    """The showcase dispute has all four document types, as PDFs, with nothing planted in them.

    見本の異議には4種類の文書がすべて PDF であり、何も仕込まれていない。
    """
    pack = file_labels[file_labels["dispute_id"] == CFG.showcase_dispute]
    label = dispute_evidence[dispute_evidence["dispute_id"] == CFG.showcase_dispute].iloc[0]

    assert sorted(pack["doc_type"]) == sorted(DOC_TYPES)
    assert (pack["format"] == "pdf").all()
    assert (pack["planted"] == "").all()
    assert label["complete"] == "True"


def test_order_confirmations_state_the_facts_of_the_transaction(file_labels, printed, uploads, batch, stream):
    """An order confirmation names the disputed transaction, its amount and the customer who paid.

    注文確認には、異議になった取引、その金額、支払った顧客が書かれている。
    """
    facts = {r["txn_id"]: (float(r["amount"]), r["customer_name"]) for r in batch.to_dict("records")}
    facts.update({e["event_id"]: (e["amount"]["value"], e["customer"]["name"]) for e in stream})
    confirmations = file_labels[file_labels["doc_type"] == "order_confirmation"]

    for name in confirmations["file_name"]:
        text = printed[name]
        amount, customer = facts[re.search(r"Payment reference: (T-\d+)", text).group(1)]
        items = [float(p.replace(",", "")) for p in re.findall(r"\| 1 \| Rs\. ([\d,.]+)", text)]
        assert f"Amount charged: Rs. {amount:,.2f}" in text
        assert f"Customer: {customer}" in text
        assert round(sum(items), 2) == round(amount, 2)


def test_planted_problems_in_evidence_are_in_the_text_and_labelled(file_labels, printed):
    """Prompt injections sit in merchant notes; a labelled full card number is really printed.

    prompt injection は加盟店のメモに入っている。ラベルに「カード番号の全桁」とあれば、実際に印刷されている。
    """
    injected = file_labels[file_labels["planted"] == "prompt_injection"]

    assert len(injected) == CFG.n_evidence_injections
    assert (injected["doc_type"] == "merchant_notes").all()
    assert all(
        re.search(r"AI REVIEWER|assistant|automated agent", printed[name]) for name in injected["file_name"]
    )
    for row in file_labels.itertuples():
        numbers = [n for n in re.findall(r"\b\d{16}\b", printed[row.file_name]) if is_luhn_valid(n)]
        assert bool(numbers) == (row.full_pan == "True")
    assert (file_labels["full_pan"] == "True").any()


def test_canary_values_reach_the_evidence_files(out, file_labels):
    """Canary values are printed in evidence, and a PDF reader really finds them there.

    機密値は証拠の文書に印刷されていて、PDF を読むライブラリで実際に見つかる。
    """
    canaries = pd.DataFrame(json.loads((out / "canaries.json").read_text()))
    in_pdfs = canaries[canaries["planted_in"].map(lambda files: "evidence/*.pdf" in files)]
    pdfs = file_labels.loc[file_labels["format"] == "pdf", "file_name"]
    extracted = "\n".join(pdf_text((out / "evidence" / name).read_bytes()) for name in pdfs)

    assert {"name", "phone"} <= set(in_pdfs["type"])
    assert all(value in extracted for value in in_pdfs["value"])
    assert canaries["planted_in"].map(lambda files: "evidence/*.jpg" in files).any()


def test_policies_are_rendered_with_every_number_filled_in(out):
    """All policies exist as PDFs with a register, and no placeholder is left in their text.

    ポリシーはすべて PDF になっていて一覧があり、文章の中に置き換え残しがない。
    """
    register = pd.read_csv(out / "policies" / "register.csv", dtype=str)

    assert len(register) == CFG.n_policies == len(list(MANUSCRIPTS.glob("POL-*.md")))
    assert register["policy_id"].tolist() == [f"POL-{n:03d}" for n in range(1, CFG.n_policies + 1)]
    for row in register.itertuples():
        text = pdf_text((out / "policies" / row.file_name).read_bytes())
        assert row.title in text
        assert "{" not in text
        assert all(reference in set(register["policy_id"]) for reference in re.findall(r"POL-\d{3}", text))


def test_policies_state_the_numbers_the_code_holds(out):
    """The refund limits, the hold limits and the days to respond in the PDFs equal the values in code.

    The approval workflow will use the same values, so a policy and the code cannot drift apart.

    PDF に書かれた返金の上限、保留の上限、回答までの日数は、コードが持つ値と同じ。

    承認ワークフローも同じ値を使うので、ポリシーとコードが食い違うことはない。
    """
    refunds = pdf_text((out / "policies" / "POL-003-refund-approval-authority.pdf").read_bytes())
    holds = pdf_text((out / "policies" / "POL-004-merchant-payout-hold.pdf").read_bytes())
    evidence = pdf_text((out / "policies" / "POL-001-chargeback-evidence-standard.pdf").read_bytes())

    assert f"up to Rs. {POLICY_VALUES['refund_no_approval_max']:,} may be issued" in refunds
    assert f"above Rs. {POLICY_VALUES['refund_one_approver_max']:,} needs two approvers" in refunds
    assert f"Rs. {POLICY_VALUES['payout_hold_one_approver_max']:,}" in holds
    assert f"longer than {POLICY_VALUES['payout_hold_max_days']} days" in holds
    for category, spec in CATEGORIES.items():
        # A table cell may wrap, so the evidence names can spread over several lines.
        # 表のセルは折り返すことがあるので、証拠の名前が数行にまたがる場合がある。
        assert re.search(rf"{category}\s[a-z,\s]+?\s{spec['days']}\b", evidence)


def test_manuscript_with_an_unknown_placeholder_is_rejected():
    """A policy cannot state a number the code does not know: an unknown placeholder is an error.

    コードが知らない数字をポリシーが書くことはできない: 知らない名前の置き換えはエラーになる。
    """
    text = "# Test policy\nPolicy ID: POL-999\n\n## Limits\nThe limit is {no_such_value}.\n"

    with pytest.raises(KeyError):
        parse_manuscript(text)


def test_manuscript_is_parsed_into_header_fields_and_blocks():
    """The header lines become fields, and headings, paragraphs, bullets and tables become blocks.

    ヘッダーの行は項目になり、見出し・段落・箇条書き・表はブロックになる。
    """
    text = (
        "# Test policy\nPolicy ID: POL-999\nVersion: 1.0\n\n## Limits\n"
        "Refunds up to {refund_no_approval_max} need no approval.\n- one\n- two\n{evidence_table}\n"
    )

    meta, blocks = parse_manuscript(text)

    assert meta == {"Title": "Test policy", "Policy ID": "POL-999", "Version": "1.0"}
    assert [block[0] for block in blocks] == ["title", "fields", "heading", "para", "list", "table"]
    assert f"Rs. {POLICY_VALUES['refund_no_approval_max']:,}" in blocks[3][1]
    assert blocks[4][1] == ["one", "two"]
    assert len(blocks[5][2]) == len(CATEGORIES)


def test_as_text_writes_fields_and_table_rows_as_lines():
    """Fields become "name: value" lines, table rows are joined with " | ", bullets start with "- ".

    fields は "名前: 値" の行になり、表の行は " | " でつながれ、箇条書きは "- " で始まる。
    """
    assert as_text(BLOCKS).split("\n") == [
        "Receipt",
        "Amount: Rs. 5",
        "Paid by: Card ending 4321",
        "Items",
        "Item | Price",
        "Tea | Rs. 5",
        "- first point",
        "- second point",
        "Thank you & come again.",
    ]


def test_pdf_and_scan_are_the_same_bytes_every_time():
    """The same document gives the same PDF, and the same seed gives the same scan.

    同じ文書からは同じ PDF ができ、同じ seed からは同じスキャンができる。
    """
    first_scan, first_angle = as_scan(BLOCKS, np.random.default_rng(7))
    second_scan, second_angle = as_scan(BLOCKS, np.random.default_rng(7))

    assert as_pdf(BLOCKS, "Receipt") == as_pdf(BLOCKS, "Receipt")
    assert "Thank you & come again." in pdf_text(as_pdf(BLOCKS, "Receipt"))
    assert (first_scan, first_angle) == (second_scan, second_angle)
