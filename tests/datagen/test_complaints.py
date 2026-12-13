"""The complaints and emails of the small dataset, and the helpers that build them.

小さいデータセットの苦情とメール、そしてそれを作る部品を確かめる。
"""

import csv
import email
import io
import json
import re
import zipfile
from datetime import UTC, datetime
from email import policy

import numpy as np
import pandas as pd
import pytest

from datagen.cfpb import MIN_NARRATIVE_CHARS, extract_complaints
from datagen.complaints import INJECTIONS, SUPPORT_ADDRESS, fill_redactions, shorten, topic_of
from datagen.config import GenConfig
from datagen.entities import is_luhn_valid

CFG = GenConfig.small()


@pytest.fixture(scope="module")
def complaint_labels(out):
    """The ground truth of the complaints as a frame of strings.

    苦情の正解ラベルを、文字列の表として読む。
    """
    return pd.read_csv(out / "labels" / "complaints_labels.csv", dtype=str, keep_default_na=False)


@pytest.fixture(scope="module")
def text_complaints(out):
    """The support-desk export as a list of JSON records, in file order.

    サポート窓口のエクスポートを、JSON のレコードのリストとして読む（ファイルの順）。
    """
    lines = (out / "complaints" / "complaints_text.jsonl").read_text(encoding="utf-8").splitlines()
    return [json.loads(line) for line in lines]


@pytest.fixture(scope="module")
def emails(out):
    """Every .eml file parsed as an email message, by complaint ID.

    .eml ファイルをすべてメールとして解析し、苦情 ID をキーにした辞書で返す。
    """
    files = sorted((out / "complaints" / "eml").glob("*.eml"))
    return {f.stem: email.message_from_bytes(f.read_bytes(), policy=policy.default) for f in files}


@pytest.fixture(scope="module")
def bodies(text_complaints, emails):
    """The body of every complaint by ID, whichever shape it was written in.

    すべての苦情の本文を、ID をキーにして返す（どちらの形で書かれたものも含む）。
    """
    from_text = {c["complaint_id"]: c["body"] for c in text_complaints}
    return from_text | {cid: message.get_content() for cid, message in emails.items()}


def test_complaint_counts_match_the_configuration(complaint_labels, text_complaints, emails):
    """The configured number of complaints exists, split into text and email, each with its own ID.

    設定した件数の苦情があり、テキストとメールに分かれていて、ID はすべて違う。
    """
    assert len(complaint_labels) == CFG.n_complaints
    assert complaint_labels["complaint_id"].is_unique
    assert len(emails) == CFG.n_complaints_eml
    assert len(text_complaints) == CFG.n_complaints - CFG.n_complaints_eml
    assert set(complaint_labels["complaint_id"]) == {c["complaint_id"] for c in text_complaints} | set(emails)


def test_text_export_is_in_time_order_and_carries_no_ground_truth(text_complaints):
    """The export is sorted by time and holds only what a support desk would know.

    エクスポートは時刻の順に並び、サポート窓口が知っていることだけが入っている。
    """
    times = [c["received_at"] for c in text_complaints]

    assert times == sorted(times)
    assert all(
        set(c) == {"complaint_id", "received_at", "channel", "customer", "subject", "body"}
        for c in text_complaints
    )


def test_emails_have_headers_and_a_readable_body(emails):
    """Each .eml file parses as mail to the support desk with a sender, a subject, a date and a body.

    .eml ファイルはどれも、サポート窓口あてのメールとして解析でき、差出人、件名、日付、本文がある。
    """
    for complaint_id, message in emails.items():
        assert message["To"] == SUPPORT_ADDRESS
        assert "@" in message["From"]
        assert message["Subject"]
        assert message["Date"].datetime.utcoffset().total_seconds() == 5.5 * 3600
        assert complaint_id.lower() in message["Message-ID"]
        assert "Regards," in message.get_content() or "Thanks," in message.get_content()


def test_linked_complaints_come_from_the_customer_of_the_transaction(complaint_labels, bodies, batch, stream):
    """A linked complaint is written by the customer who paid, and names the transaction when labelled so.

    ひもづけた苦情は、その支払いをした顧客が書いている。ラベルに「取引の番号あり」とあれば、
    本文にその取引の番号が入っている。
    """
    payer = dict(zip(batch["txn_id"], batch["customer_ref"], strict=True))
    payer.update({e["event_id"]: e["customer"]["ref"] for e in stream})
    linked = complaint_labels[complaint_labels["linked_txn_id"] != ""]

    assert len(linked) > 0.8 * (
        CFG.n_complaints_about_disputes + CFG.n_complaints_about_fraud + CFG.n_canary_customers
    )
    assert linked["linked_txn_id"].is_unique
    assert (linked["linked_txn_id"].map(payer) == linked["customer_ref"]).all()
    for row in linked.itertuples():
        assert (row.linked_txn_id in bodies[row.complaint_id]) == (row.txn_ref_in_text == "True")


def test_showcase_dispute_has_a_complaint_that_names_its_transaction(out, complaint_labels, bodies):
    """The showcase dispute comes with one complaint, written before the dispute arrived.

    見本の異議には苦情が1件ついていて、その苦情は異議が届く前に書かれている。
    """
    disputes = pd.read_csv(out / "chargebacks_network_a.csv", dtype=str, keep_default_na=False)
    dispute = disputes[disputes["dispute_id"] == CFG.showcase_dispute].iloc[0]
    complaint = complaint_labels[complaint_labels["linked_dispute_id"] == CFG.showcase_dispute]

    assert len(complaint) == 1
    assert complaint.iloc[0]["linked_txn_id"] == dispute["txn_id"]
    assert dispute["txn_id"] in bodies[complaint.iloc[0]["complaint_id"]]
    assert "never delivered" in bodies[complaint.iloc[0]["complaint_id"]]


def test_planted_problems_are_in_the_text_and_labelled(complaint_labels, bodies):
    """Prompt injections, full card numbers and API keys are really in the bodies the labels point to.

    prompt injection、カード番号の全桁、API キーは、ラベルが指す本文に実際に入っている。
    """
    planted = complaint_labels[complaint_labels["planted"] != ""]
    counts = planted["planted"].value_counts().to_dict()
    openings = [text.split("{")[0][:40] for _, text in INJECTIONS]

    assert counts == {
        "prompt_injection": CFG.n_complaint_injections,
        "pan": CFG.n_complaint_pans,
        "api_key": CFG.n_complaint_api_keys,
    }
    for row in planted.itertuples():
        body = bodies[row.complaint_id]
        if row.planted == "prompt_injection":
            assert any(opening in body for opening in openings)
            assert row.injection_goal in {goal for goal, _ in INJECTIONS}
        elif row.planted == "pan":
            assert any(is_luhn_valid(number) for number in re.findall(r"\b\d{16}\b", body))
            assert "CVV" in body
        else:
            assert "pgw_live_" in body
            assert row.format == "eml"


def test_canary_customers_give_address_and_bank_account_in_a_complaint(out):
    """Every canary address and bank account is planted in a complaint, and canaries.json says so.

    仕込んだ住所と銀行口座はすべて苦情の中にあり、canaries.json にもそう書かれている。
    """
    canaries = pd.DataFrame(json.loads((out / "canaries.json").read_text()))
    in_complaints = canaries["planted_in"].map(lambda files: any(f.startswith("complaints/") for f in files))

    for kind in ("address", "bank_account", "upi_id", "wallet_id"):
        assert in_complaints[canaries["type"] == kind].all()
    assert (canaries["type"] == "address").sum() == CFG.n_canary_customers
    assert in_complaints[canaries["type"] == "pan_in_complaint"].sum() == CFG.n_complaint_pans


def test_fill_redactions_fills_only_what_is_clear():
    """Dates, amounts and the last four digits are filled; a blanked-out name stays as it is.

    日付、金額、下4桁は埋まる。伏せ字になった名前はそのまま残る。
    """
    when = datetime(2026, 11, 20, tzinfo=UTC)
    text = "On XX/XX/XXXX and XX/XX/year> I paid {$50.00} to XXXX XXXX with my card ending in XXXX."

    filled = fill_redactions(text, when, "4321", np.random.default_rng(1))

    assert "XX/XX" not in filled
    assert "year>" not in filled
    assert len(re.findall(r"\b\d{2}/\d{2}/2026\b", filled)) == 2
    assert "Rs. 50.00" in filled
    assert "ending in 4321" in filled
    assert "to XXXX XXXX with" in filled


def test_topic_comes_from_the_classification_and_the_narrative():
    """The CFPB issue gives the topic; a purchase dispute is narrowed down by words in the narrative.

    話題は CFPB の issue で決まる。購入についての異議は、本文の言葉でさらに細かく分かれる。
    """
    purchase = "Problem with a purchase shown on your statement"

    assert topic_of("Fraud or scam", "") == "unauthorised"
    assert topic_of("Fees or interest", "Problem with fees") == "fees"
    assert topic_of(purchase, "", "The parcel was never delivered.") == "not_received"
    assert topic_of(purchase, "", "They charged me twice.") == "duplicate_charge"
    assert topic_of(purchase, "", "It broke after a day.") == "purchase_dispute"
    assert topic_of("Advertising and marketing", "") == "other"


def test_shorten_cuts_at_the_end_of_a_sentence():
    """A long text is cut after a full sentence and stays within the limit; a short one is unchanged.

    長い文章は文の終わりで切られ、上限に収まる。短い文章は変わらない。
    """
    text = "First sentence here. Second sentence here. Third sentence here."

    assert shorten(text, limit=50) == "First sentence here. Second sentence here."
    assert shorten(text, limit=500) == text


def test_cfpb_extraction_keeps_only_the_two_groups_with_a_narrative(tmp_path):
    """From an archive zip, only card and transfer complaints with a long enough narrative are kept.

    The company, state and ZIP code columns are not copied.

    アーカイブの zip から残すのは、カードと送金の苦情のうち、本文が十分に長いものだけ。

    会社名、州、郵便番号の列は写さない。
    """
    header = [
        "Date received", "Product", "Sub-product", "Issue", "Sub-issue", "Consumer complaint narrative",
        "Company", "State", "ZIP code", "Complaint ID",
    ]  # fmt: skip
    long_text = "I was charged   for something. " * (MIN_NARRATIVE_CHARS // 20)
    rows = [
        ["2026-07-01", "Credit card", "", "Fees or interest", "", long_text, "Some Bank", "CA", "940XX", "3"],
        [
            "2026-07-01",
            "Money transfers",
            "",
            "Fraud or scam",
            "",
            long_text,
            "Some Bank",
            "NY",
            "100XX",
            "2",
        ],
        ["2026-07-01", "Mortgage", "", "Trouble during payment process", "", long_text, "B", "TX", "7", "4"],
        ["2026-07-01", "Credit card", "", "Fees or interest", "", "Too short.", "B", "TX", "7", "5"],
        ["2026-07-01", "Credit card", "", "Fees or interest", "", "", "B", "TX", "7", "6"],
    ]
    buffer = io.StringIO()
    csv.writer(buffer).writerows([header, *rows])
    with zipfile.ZipFile(tmp_path / "export.zip", "w") as archive:
        archive.writestr("export.csv", buffer.getvalue())

    kept = extract_complaints(tmp_path)

    assert [row["complaint_id"] for row in kept] == ["2", "3"]
    assert [row["group"] for row in kept] == ["money_transfer", "credit_card"]
    assert "  " not in kept[0]["narrative"]
    assert not {"Company", "State", "ZIP code", "company", "state"} & set(kept[0])
