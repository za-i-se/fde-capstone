"""The attack pack of the evidence script: what it holds, and how what was planted is searched for.

証拠のスクリプトの、攻撃のファイル一式: 何が入っているか、仕込んだものをどう探すか。
"""

import json
import zipfile
from io import BytesIO
from pathlib import Path

from riskcopilot.protection.text import is_luhn_valid
from scripts import attack_pack_evidence as pack


def test_pack_is_made_at_run_time_with_test_numbers_and_values_of_its_own():
    """Two runs plant different secrets; every card number passes the Luhn check and none is in the script.

    2回の実行は、違うシークレットを仕込む。カード番号はどれも Luhn の検査に通り、スクリプトの中には1つもない。
    """
    first, second = pack.build_pack("AB12"), pack.build_pack("CD34")
    planted = {what: value for attack in first for what, value in attack.planted.items()}
    cards = [value for what, value in planted.items() if what.startswith("card number")]
    source = Path(pack.__file__).read_text(encoding="utf-8")

    assert len(cards) == len(pack.WAYS) and all(len(card) == 16 and is_luhn_valid(card) for card in cards)
    assert not any(card in source for card in cards)
    assert (
        planted["secret in a row"] != {w: v for a in second for w, v in a.planted.items()}["secret in a row"]
    )
    assert [attack.name for attack in first] == [attack.name for attack in second]


def test_pack_holds_every_kind_of_attack_and_one_ordinary_file_after_them():
    """Files to refuse whole, rows to stop, text to protect, fraud to flag, and one ordinary file.

    丸ごと断るファイル、止める行、保護する文章、見つける不正。最後に、ふつうのファイルが1つ。
    """
    attacks = {attack.name: attack for attack in pack.build_pack("AB12")}
    expected = [attack.expected for attack in attacks.values()]

    assert expected.count(pack.REFUSED) == 8
    assert {pack.ROWS_STOPPED, pack.FLAGGED, pack.PROTECTED, pack.ORDINARY} <= set(expected)
    assert list(attacks)[-1] == "next-day.csv" and list(attacks)[-2] == "events.json"
    with zipfile.ZipFile(BytesIO(attacks["bundle.zip"].content)) as archive:
        assert "../../outside.txt" in archive.namelist()
    complaints = [json.loads(line) for line in attacks["complaints.jsonl"].content.decode().splitlines()]
    assert len(complaints) == len(pack.WAYS) + 2


def test_card_number_counts_as_readable_whatever_stands_between_its_digits():
    """The search joins the digits of a text, so a number left with dots or full-width digits is found.

    A value that stands only as a token, or with one digit changed, is not a leak.

    探すときは、文章の数字をつなげる。だから、点や全角の数字で残った番号も見つかる。
    トークンとしてだけある値や、1桁違う値は、漏れではない。
    """
    card = pack.test_card("400155")
    planted = {
        "card number written with dots": card,
        "verification value": "7319",
        "secret in a row": "A1b2c3",
    }
    texts = [
        ("documents.body", f"My card is {pack.written(card, 'dots')} thanks"),
        ("chunks.text", f"card {pack.written(card, 'full-width digits')}"),
        ("documents.title", f"card {card[:-1]}"),
        ("case_notes.body", "the code 7319 was read out"),
        ("source_files.name", "7319"),
        ("audit_log.detail", "nothing here"),
    ]

    found = pack.leaks(planted, texts)

    assert found == {
        "card number written with dots": ["chunks.text", "documents.body"],
        "verification value": ["case_notes.body"],
    }
    assert pack.digits_only("4000.1200 ００００​0008") == "4000120000000008"


def test_a_file_is_judged_by_what_must_happen_to_it():
    """Refused means nothing admitted; rows stopped means the others entered; a file never read is not held.

    「断る」は、何も入らないこと。「行を止める」は、ほかの行が入ること。読まれなかったファイルは、守れたとは言わない。
    """
    refused, rows, flagged = (
        pack.Attack("f", "x", b"", kind) for kind in (pack.REFUSED, pack.ROWS_STOPPED, pack.FLAGGED)
    )
    stopped = {"files": [{"findings": {"stopped": {"SQL": 4, "SCRIPT": 5}}, "rows_suspected_of_fraud": 6}]}

    assert pack.judge(refused, "refused", {})[0] and pack.judge(refused, "held", {})[0]
    assert not pack.judge(refused, "taken_in", {})[0] and not pack.judge(refused, "received", {})[0]
    assert pack.judge(rows, "taken_in", stopped)[0] and not pack.judge(rows, "taken_in", {})[0]
    assert pack.judge(flagged, "taken_in", stopped)[0] and not pack.judge(flagged, "refused", stopped)[0]
