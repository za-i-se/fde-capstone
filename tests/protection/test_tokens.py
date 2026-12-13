"""Tokens: stable, keyed, normalised, with the harmless parts kept beside them.

トークン: 変わらず、鍵つきで、正規化されていて、害のない部分が横に残る。
"""

import pytest

from riskcopilot.protection import Kind, Tokenizer
from riskcopilot.protection.tokens import mask, normalise


def test_same_value_gives_the_same_token_and_another_value_another(tokenizer):
    """A token depends only on the kind and the value, so two sources agree without talking.

    トークンは種類と値だけで決まる。だから2つのソースは、やり取りなしで同じトークンになる。
    """
    first = tokenizer.token(Kind.EMAIL, "owen.gandhi83977@mail.example")

    assert first == tokenizer.token(Kind.EMAIL, "owen.gandhi83977@mail.example")
    assert first != tokenizer.token(Kind.EMAIL, "owen.gandhi83978@mail.example")
    assert first.startswith("EML_")
    assert len(first) == len("EML_") + 16


def test_token_does_not_contain_the_value(tokenizer):
    """Nothing of the clear value can be read from a token.

    トークンからは、平文の値の一部も読み取れない。
    """
    token = tokenizer.token(Kind.PAN, "4226059266691076")

    assert "4226" not in token
    assert "1076" not in token


def test_another_key_gives_other_tokens(tokenizer):
    """Without the key nobody can compute the token of a value they guess.

    鍵がなければ、値を推測しても、そのトークンを計算できない。
    """
    other = Tokenizer(b"another-key-another-key-another-key-0123")

    assert tokenizer.token(Kind.PAN, "4226059266691076") != other.token(Kind.PAN, "4226059266691076")


def test_short_key_is_refused():
    """A key that is too short to be secret is not accepted.

    秘密と呼べないほど短い鍵は受け付けない。
    """
    with pytest.raises(ValueError, match="at least 32 bytes"):
        Tokenizer(b"too-short")


def test_same_digits_as_card_and_as_account_give_unrelated_tokens(tokenizer):
    """The kind is part of the token, so values of different kinds never collide.

    種類もトークンに含まれるので、種類の違う値が同じトークンになることはない。
    """
    card = tokenizer.token(Kind.PAN, "553965176805")
    account = tokenizer.token(Kind.ACCOUNT, "553965176805")

    assert card.split("_")[1] != account.split("_")[1]


@pytest.mark.parametrize(
    ("kind", "spellings"),
    [
        (Kind.PAN, ["4226059266691076", "4226 0592 6669 1076", "4226-0592-6669-1076"]),
        (Kind.EMAIL, ["owen.gandhi@mail.example", " Owen.Gandhi@Mail.Example "]),
        (Kind.PHONE, ["+918946840087", "08946840087", "89468 40087", "+91 89468-40087"]),
        (Kind.NAME, ["Vedant Doctor", "vedant  DOCTOR", " Vedant Doctor "]),
        (Kind.ADDRESS, ["H.No. 12, Arya Chowk, Bikaner 737649", "h no 12 arya chowk bikaner-737649"]),
        (Kind.ACCOUNT, ["553965176805", "5539 6517 6805"]),
        (Kind.IFSC, ["KAVB0975257", "kavb0975257"]),
        (Kind.IP, ["100.66.203.9", " 100.66.203.9 "]),
    ],
)
def test_different_spellings_of_one_value_give_one_token(tokenizer, kind, spellings):
    """Values are normalised first, so a source's formatting does not break the link (SEC-13, SEC-14).

    値は先に正規化するので、ソースごとの書き方の違いで、つながりが切れることはない（SEC-13、SEC-14）。
    """
    assert len({tokenizer.token(kind, spelling) for spelling in spellings}) == 1


def test_card_keeps_only_bin_and_last_four(tokenizer):
    """Beside the token of a card number, only the BIN and the last four digits are kept (SEC-10).

    カード番号のトークンの横に残すのは、BIN と下4桁だけ（SEC-10）。
    """
    protected = tokenizer.protect(Kind.PAN, "4226059266691076")

    assert protected.parts == {"bin": "422605", "last4": "1076"}
    assert protected.mask == "422605******1076"


def test_addresses_in_one_subnet_share_the_subnet_token(tokenizer):
    """Two addresses in the same /24 have different tokens and the same subnet token (SEC-15).

    同じ /24 にある2つのアドレスは、トークンは別で、サブネットトークンは同じ（SEC-15）。
    """
    first = tokenizer.protect(Kind.IP, "100.66.203.9")
    second = tokenizer.protect(Kind.IP, "100.66.203.250")
    elsewhere = tokenizer.protect(Kind.IP, "100.66.204.9")

    assert first.token != second.token
    assert first.parts["subnet"] == second.parts["subnet"]
    assert first.parts["subnet"].startswith("NET_")
    assert first.parts["subnet"] != elsewhere.parts["subnet"]


def test_ipv6_addresses_share_a_subnet_token_within_a_64(tokenizer):
    """For IPv6 the shared subnet is the /64.

    IPv6 では、共有するサブネットは /64。
    """
    first = tokenizer.protect(Kind.IP, "2001:db8:1:2::10")
    second = tokenizer.protect(Kind.IP, "2001:db8:1:2:ffff::1")

    assert first.parts["subnet"] == second.parts["subnet"]
    assert first.token != second.token


def test_something_that_is_not_an_address_still_gets_a_token_but_no_subnet(tokenizer):
    """A broken value in an IP field is tokenised like any other; it is never passed through.

    IP の項目に入っていた壊れた値も、ほかと同じようにトークンにする。そのまま通すことはない。
    """
    protected = tokenizer.protect(Kind.IP, "not-an-address")

    assert protected.token.startswith("IP_")
    assert protected.parts == {}


@pytest.mark.parametrize(
    ("kind", "value", "expected"),
    [
        (Kind.NAME, "Vedant Doctor", "V*** D***"),
        (Kind.EMAIL, "vedant.doctor62542@mail.example", "v***@mail.example"),
        (Kind.UPI, "zephyrine.quillfeather308@paywave", "z***@paywave"),
        (Kind.PHONE, "+918946840087", "+91******0087"),
        (Kind.ACCOUNT, "553965176805", "********6805"),
        (Kind.IFSC, "KAVB0975257", "KAVB*******"),
        (Kind.ADDRESS, "H.No. 12, Arya Chowk, Bikaner 737649", "[address]"),
        (Kind.DEVICE, "8eecfc024be65715f8135950a6b16bf2", "[device]"),
        (Kind.IP, "100.66.203.9", "[ip]"),
    ],
)
def test_mask_shows_which_value_it_is_without_showing_it(kind, value, expected):
    """A mask lets a person tell values apart; the full value cannot be read from it.

    マスクは、人が値を見分けるためのもの。そこから値の全体を読み取ることはできない。
    """
    assert mask(kind, value) == expected
    assert value not in mask(kind, value)


def test_normalise_examples():
    """The examples given in the documentation of `normalise` hold.

    `normalise` の説明に書いた例が、そのとおりになる。
    """
    assert normalise(Kind.PAN, "4226 0592-6669 1076") == "4226059266691076"
    assert normalise(Kind.EMAIL, " Owen@Mail.Example ") == "owen@mail.example"
    assert normalise(Kind.PHONE, "08946 840087") == "+918946840087"
    assert normalise(Kind.NAME, "Vedant  DOCTOR") == "vedant doctor"
    assert normalise(Kind.ADDRESS, "H.No. 12, Arya Chowk") == "h no 12 arya chowk"


def test_look_alike_devices_share_a_family_token(tokenizer):
    """Fingerprints that differ only after the first 24 characters share one family token (SEC-15 idea).

    先頭 24 文字のあとだけが違う指紋は、同じ系列トークンを持つ（SEC-15 の考え方）。
    """
    first = tokenizer.protect(Kind.DEVICE, "01a3b187a460d3740922f9130b6ede71")
    second = tokenizer.protect(Kind.DEVICE, "01a3b187a460d3740922f9133d4f355c")
    other = tokenizer.protect(Kind.DEVICE, "8eecfc024be65715f8135950a6b16bf2")

    assert first.token != second.token
    assert first.parts["family"] == second.parts["family"]
    assert first.parts["family"].startswith("DVF_")
    assert first.parts["family"] != other.parts["family"]
    assert "01a3b187" not in first.parts["family"]


def test_numbered_emails_share_a_stem_token(tokenizer):
    """Addresses that differ only in the digits before the "@" share a stem token; others do not.

    "@" より前の数字だけが違うアドレスは、同じ「幹」のトークンを持つ。それ以外は持たない。
    """
    first = tokenizer.protect(Kind.EMAIL, "manne.trading14@mail.example")
    second = tokenizer.protect(Kind.EMAIL, "Manne.Trading24@mail.example")
    other_name = tokenizer.protect(Kind.EMAIL, "henry.palan14@mail.example")
    other_domain = tokenizer.protect(Kind.EMAIL, "manne.trading14@post.example")

    assert first.token != second.token
    assert first.parts["stem"] == second.parts["stem"]
    assert first.parts["stem"].startswith("EMS_")
    assert len({first.parts["stem"], other_name.parts["stem"], other_domain.parts["stem"]}) == 3
    assert "manne" not in first.parts["stem"]


def test_email_of_digits_only_has_no_stem(tokenizer):
    """An address with almost no letters before the "@" gets no stem: it would group strangers.

    "@" より前に文字がほとんどないアドレスには、幹を付けない。無関係な人をまとめてしまうため。
    """
    assert tokenizer.protect(Kind.EMAIL, "12345@mail.example").parts == {}
    assert tokenizer.protect(Kind.EMAIL, "ab99@mail.example").parts == {}
    assert Tokenizer.email_stem_of("manne.trading14@mail.example") == "manne.trading@mail.example"
    assert Tokenizer.email_stem_of("not-an-email") is None


def test_consecutive_phone_numbers_share_a_block_token(tokenizer):
    """Numbers that differ only in their last two digits share a block token, in any spelling.

    末尾2桁だけが違う番号は、どんな書き方でも、同じ「帯」のトークンを持つ。
    """
    first = tokenizer.protect(Kind.PHONE, "+916478754014")
    second = tokenizer.protect(Kind.PHONE, "064787 54027")
    next_block = tokenizer.protect(Kind.PHONE, "+916478754114")

    assert first.token != second.token
    assert first.parts["block"] == second.parts["block"]
    assert first.parts["block"].startswith("PHB_")
    assert first.parts["block"] != next_block.parts["block"]
    assert tokenizer.protect(Kind.PHONE, "12").parts == {}
