"""The shared parts of the API that need no database: the name check on notes.

データベースの要らない、API の共有の部品のテスト: 調査メモの氏名の検査。
"""

import pytest

from riskcopilot.api.services import Services
from riskcopilot.config import Settings


@pytest.fixture(scope="module")
def names():
    """The real name check (Presidio with the small English model). / 本物の氏名の検査。"""
    return Services(Settings(), "unused").names


@pytest.mark.parametrize(
    "note",
    [
        "Rahul Sharma called about the device.",
        "Mr Anil Kumar says he never ordered.",
    ],
)
def test_note_that_names_a_person_is_recognised(names, note):
    """A full name in a note is found, so the note is refused. / メモの中の氏名は見つかり、メモは断られる。"""
    assert names(note)


@pytest.mark.parametrize(
    "note",
    [
        "Three accounts share one device and one delivery address.",
        "Customer CUST-55099697 used DEV_abcdefghijklmnop at merchant M-20431 twice.",
        "Ring RING-97ec3f5705: dispute CB-77812 and case 18321 share EML_abcdefghijklmnop.",
    ],
)
def test_note_written_with_tokens_and_ids_is_not_taken_for_a_name(names, note):
    """Tokens and record IDs, which notes are meant to be written with, are not mistaken for names.

    メモを書くのに使うことになっているトークンと記録の ID は、氏名と取り違えられない。
    """
    assert not names(note)
