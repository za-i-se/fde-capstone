"""Free-text protection: each step on small examples, then the whole small dataset.

自由な文章の保護: 小さな例で段ごとに確かめ、そのあと小さいデータセット全体で確かめる。
"""

import json
import logging
import subprocess
import sys

import pytest

from riskcopilot.protection import Kind, Protector, Span, TextProtector
from riskcopilot.protection.text import card_number_spans, is_luhn_valid, remaining_shapes


@pytest.fixture
def protect(tokenizer, vault):
    """A text protector without a detector: steps 1 to 4 only.

    検出の部品を持たない、文章を保護する部品: 1〜4 段だけ。
    """
    return TextProtector(tokenizer, vault)


class FakeDetector:
    """A detector that reports every occurrence of fixed words as a name.

    決まった言葉が出てくる箇所をすべて氏名として報告する、検出の部品の代役。
    """

    def __init__(self, *words: str) -> None:
        """Remember the words to report.

        報告する言葉を覚えておく。
        """
        self._words = words

    def detect(self, text: str) -> list[Span]:
        """A span for the first occurrence of each word that is in `text`.

        `text` にある言葉それぞれについて、最初に出てくる箇所を範囲として返す。
        """
        return [Span(text.index(w), text.index(w) + len(w), Kind.NAME) for w in self._words if w in text]


@pytest.mark.parametrize(
    ("text", "secret", "name"),
    [
        (
            "headers dumped: X-Api-Key=pgw_live_b432f3c9c1331550467618b1deeca81c",
            "pgw_live_b432f3c9",
            "api_key",
        ),
        (
            "sent Authorization: Bearer rlttSKayDhZoX4oPMieRGM-QIsXs7LTpT6LibXOV",
            "rlttSKayDhZoX4oP",
            "bearer_token",
        ),
        ("SFTP login failed for user=m20124_ops password=jCvhDZOc8kN5o5", "jCvhDZOc8kN5o5", "password"),
        ("I can log in with the password RUMRCwyEwKnp1v, so it is fine", "RUMRCwyEwKnp1v", "password"),
        ("the api key is 9f8e7d6c5b4a39281706f5e4 as before", "9f8e7d6c5b4a3928", "api_key"),
    ],
)
def test_secrets_are_removed_and_an_event_is_raised(protect, text, secret, name):
    """A secret leaves a marker that names its kind; the value is gone and not stored (SEC-16, SEC-18).

    シークレットは、種類の入った目印に置き換わる。値は消え、保管もされない（SEC-16、SEC-18）。
    """
    result = protect(text)

    assert secret not in result.text
    assert f"[SECRET:{name} removed]" in result.text
    assert [(e.kind, e.detail) for e in result.events] == [("secret_removed", name)]
    assert result.masks == {}


def test_private_key_block_is_removed(protect):
    """A pasted private key is removed as a whole.

    貼り付けられた秘密鍵は、まるごと取り除く。
    """
    text = "our key:\n-----BEGIN RSA PRIVATE KEY-----\nMIIEow...\nabc\n-----END RSA PRIVATE KEY-----\nthanks"
    result = protect(text)

    assert "MIIEow" not in result.text
    assert result.text.startswith("our key:\n[SECRET:private_key removed]")


def test_card_number_becomes_the_same_token_as_in_a_transaction(protect, tokenizer, vault):
    """A card number in text gets the PAN token of that number; CVV and expiry beside it are removed.

    文中のカード番号は、その番号の PAN トークンになる。横にある CVV と有効期限は取り除く。
    """
    result = protect("My card number is 4226059266691076, expiry 04/28, CVV 564.")
    token = tokenizer.token(Kind.PAN, "4226059266691076")

    assert result.text == f"My card number is {token}, expiry [card expiry removed], CVV [CVV removed]."
    assert {e.kind for e in result.events} == {"card_number_in_text", "cvv_removed"}
    assert result.masks[token] == "422605******1076"
    assert token not in vault


@pytest.mark.parametrize(
    "text",
    [
        "card_number=4001317634757180 expiry=03/31 cvv=524",
        "paid with 4001 3176 3475 7180.",
        "paid with 4001-3176-3475-7180 yesterday",
    ],
)
def test_card_number_is_found_in_several_spellings(protect, tokenizer, text):
    """Spaces, dashes and a full stop after the number do not hide it, and the token is the same.

    空白、ハイフン、直後の句点があっても見つかり、トークンは同じになる。
    """
    result = protect(text)

    assert tokenizer.token(Kind.PAN, "4001317634757180") in result.text
    assert "7180" not in result.text.replace(tokenizer.token(Kind.PAN, "4001317634757180"), "")
    assert "524" not in result.text


CARD = "4001317634757180"
GROUPS = [CARD[start : start + 4] for start in range(0, 16, 4)]
WIDE = str.maketrans("0123456789", "０１２３４５６７８９")


@pytest.mark.parametrize(
    "number",
    [
        ".".join(GROUPS),
        "/".join(GROUPS),
        "_".join(GROUPS),
        "  ".join(GROUPS),
        "\u00a0".join(GROUPS),
        " - ".join(GROUPS),
        "\n".join(GROUPS),
        CARD[:8] + "\n" + CARD[8:],
        "\u200b".join(CARD),
        CARD.translate(WIDE),
        " ".join(GROUPS).translate(WIDE),
        "\u2013".join(GROUPS),
    ],
    ids=["dots", "slashes", "underscores", "two spaces", "non-breaking spaces", "spaced hyphens",
         "one group a line", "a line break", "zero width", "full-width digits", "full-width in groups",
         "en dashes"],
)  # fmt: skip
def test_card_number_is_found_however_it_is_written_and_the_exit_check_sees_it_too(
    protect, tokenizer, number
):
    """A card number in groups, across a line break, with unseen characters or in another script is found.

    Finding 1 of docs/vuln/report.md: written with dots, slashes, underscores, two spaces,
    non-breaking spaces or a line break, a number used to stay in the stored text in clear, and
    the check at the exits (`remaining_shapes`) did not see it either.

    組に分けて書いた・改行をまたぐ・見えない文字を挟んだ・ほかの文字体系で書いたカード番号も、トークンになる。
    docs/vuln/report.md の指摘 1: 点、スラッシュ、下線、2つの空白、改行しない空白、改行で書かれた番号は、
    保存する文章に平文のまま残り、出口の検査（`remaining_shapes`）も見つけられなかった。
    """
    text = f"I was charged twice. My card is {number} and I want one charge back."

    result = protect(text)
    readable = "".join(str(int(character)) for character in result.text if character.isdigit())

    assert tokenizer.token(Kind.PAN, CARD) in result.text or CARD not in readable
    assert CARD not in readable.replace(tokenizer.token(Kind.PAN, CARD)[-16:], "")
    assert "card_number_in_text" in {event.kind for event in result.events}
    assert "pan" in remaining_shapes(text)


@pytest.mark.parametrize(
    "text",
    [
        "retry from 100.66.203.9 and 100.66.203.10 after 1200.50 and 3400.75",
        "totals 1200.00 1300.00 1400.00 1500.00 for the four weeks",
        "order 4001.3176.3475.7181 was shipped",
        "on 2026/12/01 at 09:30 and 2026/12/02 at 10:45",
        "call +91 98765 43210 or 022 2345 6789",
        "ref 1234-5678 and ref 8765-4321",
    ],
    ids=["addresses and amounts", "a row of amounts", "grouped digits that fail the check", "dates",
         "phone numbers", "short references"],
)  # fmt: skip
def test_grouped_digits_that_are_no_card_number_are_not_taken_for_one(text):
    """Addresses, amounts, dates, phone numbers and digits that fail the Luhn check are no card numbers.

    アドレス、金額、日付、電話番号、Luhn の検査に通らない組の数字は、カード番号ではない。
    """
    assert card_number_spans(text) == []


@pytest.mark.parametrize(
    "text",
    [
        "セキュリティコードは 564 です",
        "カード裏のセキュリティ番号:564",
        "the card code is 564",
        "CVV２は564です",
    ],
)
def test_verification_value_is_removed_next_to_a_japanese_label_too(protect, text):
    """A verification value is taken out after "セキュリティコード" as after "CVV": it must never be stored.

    セキュリティコードは、"CVV" の後ろと同じく「セキュリティコード」の後ろでも取り除く。保存してはいけない値。
    """
    result = protect(text)

    assert "564" not in result.text and "[CVV removed]" in result.text


def test_number_that_fails_the_luhn_check_is_not_a_card(protect):
    """Sixteen digits that are not a card number (here a memory address in a log) are left alone.

    カード番号でない 16 桁（ここではログの中のメモリのアドレス）には手を付けない。
    """
    text = "BIOS-e820: 0000000000100000 - 0000000007eae000 (usable)"

    assert not is_luhn_valid("0000000000100000")
    assert protect(text).text == text


@pytest.mark.parametrize(
    ("kind", "value", "text"),
    [
        (Kind.EMAIL, "vedant.doctor62542@mail.example", "reply to vedant.doctor62542@mail.example please"),
        (
            Kind.UPI,
            "zephyrine.quillfeather308@paywave",
            "my UPI ID zephyrine.quillfeather308@paywave or wallet",
        ),
        (Kind.PHONE, "+918946840087", "call +918946840087."),
        (Kind.PHONE, "+918946840087", "call 089468 40087 today"),
        (Kind.IP, "100.96.236.43", "IP address 100.96.236.43. The customer"),
        (Kind.IFSC, "KAVB0975257", "IFSC KAVB0975257, thanks"),
        (Kind.ACCOUNT, "933139217795", "to the account 933139217795/KAVB0975257 on 18 Nov"),
        (Kind.ACCOUNT, "553965176805", "send it to my bank account 553965176805, IFSC KAVB0975257"),
        (Kind.WALLET, "WLT9368663879", "or my wallet WLT9368663879."),
        (Kind.DEVICE, "ad5f1f8c8b9323102c982f3a95e7159c", "device ad5f1f8c8b9323102c982f3a95e7159c, IP"),
        (
            Kind.ADDRESS,
            "H.No. 12, Arya Chowk, Bikaner 737649",
            "address is H.No. 12, Arya Chowk, Bikaner 737649. If",
        ),
        (Kind.ADDRESS, "77, Dani Ganj, Danapur-571500", "Delivery address: 77, Dani Ganj, Danapur-571500"),
        (
            Kind.ADDRESS,
            "12/345, Bose Path, Vasai-Virar 362802",
            "lives at 12/345, Bose Path, Vasai-Virar 362802",
        ),
    ],
)
def test_pattern_gives_the_token_of_the_value(protect, tokenizer, kind, value, text):
    """A value found by a pattern gets the token the same value has in a structured field (SEC-13, SEC-14).

    パターンで見つけた値は、同じ値が決まった項目にあるときと同じトークンになる（SEC-13、SEC-14）。
    """
    result = protect(text)

    assert tokenizer.token(kind, value) in result.text
    assert value not in result.text


def test_vaultable_values_found_in_text_can_be_unmasked(protect, vault, tokenizer):
    """An email address found in text is stored in the vault like one from a structured field.

    文中で見つけたメールアドレスは、決まった項目のものと同じように保管庫に入る。
    """
    protect("reply to vedant.doctor62542@mail.example please")

    assert vault.reveal(tokenizer.token(Kind.EMAIL, "vedant.doctor62542@mail.example")).endswith(
        "@mail.example"
    )


def test_api_key_is_not_also_taken_for_a_device_fingerprint(protect):
    """Where two steps find overlapping text, the earlier step wins: the key is removed as a secret.

    2つの段が重なる箇所を見つけたら、前の段が勝つ: キーは、シークレットとして取り除かれる。
    """
    result = protect("X-Api-Key=pgw_live_b432f3c9c1331550467618b1deeca81c")

    assert result.text == "X-Api-Key=[SECRET:api_key removed]"
    assert result.found == {"1:removed": 1}


def test_known_values_are_found_whatever_their_case_and_spacing(protect, tokenizer):
    """The sender's own name is replaced wherever it is written out, also in another case.

    差出人自身の氏名は、書かれている箇所すべてで置き換わる。大文字小文字が違っていても同じ。
    """
    token = tokenizer.token(Kind.NAME, "Vedant Doctor")
    result = protect("Regards,\nVedant Doctor\n\nsent by VEDANT  DOCTOR", [(Kind.NAME, "Vedant Doctor")])

    assert result.text == f"Regards,\n{token}\n\nsent by {token}"
    assert result.found == {"3:NAME": 2}


def test_a_word_of_a_known_name_is_found_on_its_own_but_not_as_an_ordinary_word(protect, tokenizer):
    """A first name or a surname written alone is replaced too; the same word in lower case stays.

    The leak measurement found complaints that greeted the customer by the first name only.

    名だけ・姓だけで書かれていても置き換わる。小文字の同じ語（ふつうの言葉）は残る。

    漏れの測定で、名だけで呼びかける苦情が残っていたため。
    """
    first, last = tokenizer.token(Kind.NAME, "Vedant"), tokenizer.token(Kind.NAME, "Doctor")
    full = tokenizer.token(Kind.NAME, "Vedant Doctor")
    result = protect(
        "Dear Vedant, my doctor said Mr Doctor called. VEDANT Doctor again.", [(Kind.NAME, "Vedant Doctor")]
    )

    assert result.text == f"Dear {first}, my doctor said Mr {last} called. {full} again."


def test_name_is_not_found_without_the_known_value_or_a_detector(protect):
    """Rules alone cannot know that two words are a name. This is what step 5 is for.

    規則だけでは、2つの言葉が氏名だとは分からない。5 段目は、このためにある。
    """
    assert protect("Regards,\nVedant Doctor").text == "Regards,\nVedant Doctor"


def test_detector_findings_are_replaced_unless_an_earlier_step_has_the_text(tokenizer, vault):
    """A name from the detector becomes a name token; a detector span inside an email does not.

    検出の部品が見つけた氏名は、氏名のトークンになる。メールアドレスの中にある範囲は、そうならない。
    """
    protect = TextProtector(tokenizer, vault, FakeDetector("Meera Nair", "vedant"))
    result = protect("Meera Nair wrote from vedant.doctor62542@mail.example")

    assert result.text == (
        f"{tokenizer.token(Kind.NAME, 'Meera Nair')} wrote from "
        f"{tokenizer.token(Kind.EMAIL, 'vedant.doctor62542@mail.example')}"
    )
    assert result.found == {"5:NAME": 1, "4:EMAIL": 1}


def test_empty_text_stays_empty(protect):
    """Nothing in, nothing out.

    空の文章は、空のまま。
    """
    assert protect("").text == ""


def test_whole_small_dataset_with_text_protection_leaves_no_canary(sources, out, tokenizer, vault, caplog):
    """With steps 1 to 4, no planted value is left in any structured source or its text fields.

    The planted names are the senders of their complaints, so step 3 finds them without a model.
    Evidence files are not part of this test: they are read from PDF in step 3.

    1〜4 段だけで、決まった形のソースとその文章の項目のどこにも、仕込んだ値が残らない。

    仕込んだ氏名は、その苦情の差出人なので、3 段目がモデルなしで見つける。
    証拠のファイルは、このテストの対象外（ステップ3で PDF から読む）。
    """
    canaries = [canary["value"] for canary in json.loads((out / "canaries.json").read_text())]
    caplog.set_level(logging.DEBUG)
    protector = Protector(tokenizer, vault, TextProtector(tokenizer, vault))
    kept = []
    events = []
    for source, records in sources:
        for record in records:
            result = protector.protect(source, record)
            kept.append(json.dumps([result.fields, result.masks]))
            events += [event.kind for event in result.events]
    everything = "\n".join(kept)

    assert [value for value in canaries if value in everything] == []
    assert [value for value in canaries if value.encode() in vault.ciphertexts()] == []
    assert [value for value in canaries if value in caplog.text] == []
    assert "[text withheld" not in everything
    assert {"secret_removed", "card_number_in_text", "cvv_removed"} <= set(events)


def test_importing_protection_does_not_load_presidio_or_spacy():
    """The scoring path can use tokens without pulling in a language model (design principle 2).

    採点の経路は、言語モデルを読み込まずにトークンを使える（設計の原則2）。
    """
    code = (
        "import sys, riskcopilot.protection; "
        "print(sorted(m for m in sys.modules if m.split('.')[0] in ('presidio_analyzer', 'spacy')))"
    )
    loaded = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, check=True)  # noqa: S603

    assert loaded.stdout.strip() == "[]"


@pytest.mark.parametrize(
    ("line", "name"),
    [
        ("Customer: Vedant Doctor", "Vedant Doctor"),
        ("Delivered to: Vedant Doctor", "Vedant Doctor"),
        ("Received by: Vedant Doctor (signature captured on the courier's device)", "Vedant Doctor"),
        ("Account holder : Zephyrine Quillfeather", "Zephyrine Quillfeather"),
    ],
)
def test_name_after_a_label_is_found_without_a_model(protect, tokenizer, line, name):
    """In a document with labelled fields, the label says that what follows is a name.

    ラベルつきの記入欄がある文書では、ラベルが「次に来るのは氏名だ」と教えてくれる。
    """
    result = protect(f"Order confirmation\n{line}\nAmount charged: Rs. 5.00")

    assert tokenizer.token(Kind.NAME, name) in result.text
    assert name not in result.text
    assert "Amount charged: Rs. 5.00" in result.text


def test_name_found_once_is_replaced_wherever_it_is_repeated(protect, tokenizer):
    """Step 6: a name recognised at its label is also replaced in the running text of the document.

    6 段目: ラベルのところで氏名だと分かったものは、その文書の本文の中でも置き換える。
    """
    token = tokenizer.token(Kind.NAME, "Vedant Doctor")
    result = protect("Customer: Vedant Doctor\nSupport log\n- Customer Vedant Doctor called twice.")

    assert result.text == f"Customer: {token}\nSupport log\n- Customer {token} called twice."
    assert result.found == {"4:NAME": 1, "6:NAME": 1}


def test_address_with_leading_zeros_inside_a_host_name_is_the_same_address(protect, tokenizer):
    """An IP written with leading zeros inside a host name gets the token of the plain address.

    ホスト名の中に、先頭にゼロを付けて書かれた IP は、ふつうの書き方のアドレスと同じトークンになる。
    """
    result = protect("connection from 59.45.101.203 (dsl-Chn-static-059.45.101.203.touchtelindia.net)")
    token = tokenizer.token(Kind.IP, "59.45.101.203")

    assert result.text == f"connection from {token} (dsl-Chn-static-{token}.touchtelindia.net)"


def test_redaction_mark_reported_by_the_detector_is_left_alone(tokenizer, vault):
    """A span that is only "XXXX XXXX" is not tokenised: there is no value behind it.

    "XXXX XXXX" だけの範囲はトークンにしない。その裏に値がないため。
    """
    protect = TextProtector(tokenizer, vault, FakeDetector("XXXX XXXX", "Meera Nair"))
    result = protect("I spoke to XXXX XXXX and then to Meera Nair.")

    assert result.text == f"I spoke to XXXX XXXX and then to {tokenizer.token(Kind.NAME, 'Meera Nair')}."
    assert len(vault) == 1
