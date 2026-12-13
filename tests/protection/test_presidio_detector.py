"""Step 5 with the real Presidio analyzer and the real language model (no stand-in).

5 段目を、本物の Presidio の Analyzer と本物の言語モデルで確かめる（代役は使わない）。
"""

import pytest

from riskcopilot.protection import Kind, TextProtector
from riskcopilot.protection.presidio_detector import DEFAULT_MODEL, PresidioDetector


@pytest.fixture(scope="module")
def detector():
    """The Presidio detector with the model the application uses. Loading it takes about a second.

    アプリが使うモデルを読み込んだ、Presidio の検出の部品。読み込みに1秒ほどかかる。
    """
    return PresidioDetector(DEFAULT_MODEL)


def test_presidio_finds_a_name_in_a_sentence(detector):
    """A person's name in running text is reported as a name span.

    文章の中の人の名前が、氏名の範囲として報告される。
    """
    text = "Yesterday I spoke with Rahul Sharma from your support team about the refund."
    names = [text[s.start : s.end] for s in detector.detect(text) if s.kind is Kind.NAME]

    assert "Rahul Sharma" in names


def test_presidio_finds_a_phone_number_written_with_spaces(detector):
    """Presidio's phone recogniser reports an Indian number in a spelling with spaces.

    Presidio の電話番号の認識ルールが、空白で区切って書かれたインドの番号を報告する。
    """
    text = "You can reach me on +91 98765 43210 after six."
    phones = [text[s.start : s.end] for s in detector.detect(text) if s.kind is Kind.PHONE]

    assert phones == ["+91 98765 43210"]


def test_name_found_by_presidio_gets_a_name_token_everywhere_in_the_text(detector, tokenizer, vault):
    """The model sees the name once; step 6 then replaces every other place it is written.

    モデルが氏名を1か所で見つけると、6 段目が、ほかに書かれている箇所もすべて置き換える。
    """
    protect = TextProtector(tokenizer, vault, detector)
    result = protect("I spoke with Rahul Sharma on Monday.\n\nsigned: RAHUL SHARMA")
    token = tokenizer.token(Kind.NAME, "Rahul Sharma")

    assert result.text == f"I spoke with {token} on Monday.\n\nsigned: {token}"
    assert vault.reveal(token) == "Rahul Sharma"


def test_presidio_alone_would_miss_what_the_rules_catch(detector, tokenizer, vault):
    """Presidio's own email recogniser rejects the reserved domain of the test data; our pattern does not.

    This is why emails, cards and accounts are found by rules and Presidio is asked for names only.

    Presidio 自身のメールの認識ルールは、テストデータの予約済みドメインを弾く。自作のパターンは弾かない。

    だから、メール・カード・口座は規則で見つけ、Presidio には氏名だけを任せる。
    """
    text = "reply to vedant.doctor62542@mail.example"

    assert [s for s in detector.detect(text) if s.kind is Kind.EMAIL] == []
    assert (
        tokenizer.token(Kind.EMAIL, "vedant.doctor62542@mail.example")
        in TextProtector(tokenizer, vault)(text).text
    )


def test_phone_number_found_only_by_presidio_is_replaced(detector, tokenizer, vault):
    """A number in a spelling our own pattern does not cover is still replaced, by step 5.

    自作のパターンが扱わない書き方の番号も、5 段目で置き換わる。
    """
    result = TextProtector(tokenizer, vault, detector)("You can reach me on +91 987 654 3210 after six.")

    assert result.text == f"You can reach me on {tokenizer.token(Kind.PHONE, '+919876543210')} after six."
    assert result.found == {"5:PHONE": 1}
