"""The vault: encrypted storage for the values an entitled person may need again.

保管庫: 権限のある人がもう一度必要とするかもしれない値を、暗号化して置く場所。
"""

import pytest
from cryptography.exceptions import InvalidTag

from riskcopilot.protection import InMemoryVault, Kind


def test_value_comes_back_and_is_not_stored_in_clear(vault):
    """A stored value can be revealed again, and the stored bytes do not contain it.

    保存した値は取り出せる。保存されているバイト列の中に、その値は含まれない。
    """
    vault.put("EML_abc", Kind.EMAIL, "owen.gandhi83977@mail.example")

    assert vault.reveal("EML_abc") == "owen.gandhi83977@mail.example"
    assert b"owen.gandhi" not in vault.ciphertexts()
    assert "EML_abc" in vault
    assert len(vault) == 1


def test_storing_the_same_token_again_changes_nothing(vault):
    """Putting a token twice keeps one entry, so a record that is ingested twice does no harm.

    同じトークンを2回入れても、エントリは1つのまま。同じレコードを2回取り込んでも害がない。
    """
    vault.put("NAM_abc", Kind.NAME, "Vedant Doctor")
    before = vault.ciphertexts()
    vault.put("NAM_abc", Kind.NAME, "Vedant Doctor")

    assert vault.ciphertexts() == before


@pytest.mark.parametrize("kind", [Kind.PAN, Kind.DEVICE, Kind.IP, Kind.SUBNET])
def test_card_numbers_and_device_data_are_refused(vault, kind):
    """A card number is never stored, so this system cannot give one back to anybody (SEC-12).

    The error names the kind and not the value.

    カード番号は決して保存しない。だからこのシステムは、誰に対してもカード番号を返せない（SEC-12）。

    エラーには種類だけが入り、値は入らない。
    """
    with pytest.raises(ValueError) as error:
        vault.put("X_abc", kind, "4226059266691076")

    assert "4226059266691076" not in str(error.value)
    assert len(vault) == 0


def test_unknown_token_cannot_be_revealed(vault):
    """Asking for a token that was never stored fails.

    保存していないトークンを求めると、失敗する。
    """
    with pytest.raises(KeyError):
        vault.reveal("EML_missing")


def test_entry_copied_under_another_token_does_not_decrypt(vault):
    """The token is bound to its ciphertext: moving an entry to another token makes it unreadable.

    トークンは暗号文に結びついている。エントリを別のトークンの下に移すと、読めなくなる。
    """
    vault.put("PHN_a", Kind.PHONE, "+918946840087")
    vault._entries["PHN_b"] = vault._entries["PHN_a"]

    with pytest.raises(InvalidTag):
        vault.reveal("PHN_b")


def test_another_key_cannot_read_the_entries(vault):
    """Without the vault key the stored entries are useless.

    保管庫の鍵がなければ、保存されたエントリは役に立たない。
    """
    vault.put("PHN_a", Kind.PHONE, "+918946840087")
    stolen = InMemoryVault(bytes(32))
    stolen._entries = dict(vault._entries)

    with pytest.raises(InvalidTag):
        stolen.reveal("PHN_a")


def test_key_must_be_32_bytes():
    """The vault key is an AES-256 key: exactly 32 bytes.

    保管庫の鍵は AES-256 の鍵で、ちょうど 32 バイト。
    """
    with pytest.raises(ValueError, match="exactly 32 bytes"):
        InMemoryVault(b"short")
