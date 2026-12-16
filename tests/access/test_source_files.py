"""Source files an administrator hands over in the console: who may, what is taken, what the intake does.

The receiving desk and the inspection have tests of their own. These test the way in from the
console and the round of the intake: only an administrator hands files over, the file is kept
unopened and private until it is read, a file that the inspection refuses is never taken in,
transactions are scored in the same round, the same content is taken in once, and every file is
deleted once read.

管理者がコンソールから渡すソースのファイル: 誰が渡せるか、何を受け取るか、intake が何をするか。

受け取りと確認には、それぞれのテストがある。ここで確かめるのは、コンソールからの入口と intake の1回の処理:
ファイルを渡せるのは管理者だけ。ファイルは読まれるまで開かず、本人のサービスだけが読める。確認が断った
ファイルは取り込まない。取引は同じ回のうちに scoring する。同じ中身は1回だけ取り込む。どのファイルも、
読んだら消す。
"""

import stat

import pytest

from riskcopilot.access import source_files
from riskcopilot.access.control import AccessDenied
from riskcopilot.access.uploads import UploadRejected
from riskcopilot.protection import Tokenizer
from riskcopilot.receiving.console import take_in_source_files
from tests.access.conftest import ADMIN, ANALYST_1, MERCHANT_A_USER
from tests.conftest import TOKEN_KEY, VAULT_KEY
from tests.inspection.test_inspection import row, table


@pytest.fixture
def desk(db, tmp_path):
    """The world, an inbox, and no source file left afterwards.

    舞台と受け取り箱。終わったら、ソースのファイルを残さない。
    """
    yield db, tmp_path / "inbox"
    db.app.rollback()
    db.owner.rollback()
    db.owner.execute("DELETE FROM source_files")
    db.owner.commit()


def hand_over(db, inbox, name: str, content: bytes) -> dict:
    """An administrator hands over one file, committed. Out: what the server answered.

    管理者がファイルを1つ渡し、確定する。出力: サーバーの答え。
    """
    taken = source_files.submit(db.app, db.access, ADMIN, name, content, inbox)
    db.app.commit()
    return taken


def read_round(db, inbox) -> dict:
    """One round of the intake over the source files. Out: counts by status.

    ソースのファイルについての、intake の1回の処理。出力: 状態ごとの数。
    """
    return take_in_source_files(db.owner, inbox, Tokenizer(TOKEN_KEY), VAULT_KEY, None, db.conninfo)


def row_of(db, file_id: str) -> tuple:
    """The status and result of a file. / ファイルの状態と結果。"""
    found = db.owner.execute(
        "SELECT status, result FROM source_files WHERE file_id = %s", (file_id,)
    ).fetchone()
    db.owner.commit()
    return found


def test_an_administrator_hands_over_a_file_that_is_kept_unopened_and_private(desk, audit_of):
    """The file waits under its ID, readable by the service only, and the hand-over is in the audit log.

    ファイルは ID の名前で待ち、サービスだけが読める。渡したことは監査ログに残る。
    """
    db, inbox = desk
    content = table([row(1), row(2)])

    taken = hand_over(db, inbox, "../Payments (Dec).CSV", content)
    waiting = inbox / source_files.path_name(taken["file_id"], taken["name"])

    assert taken["status"] == "received" and taken["name"] == "Payments_Dec.csv"
    assert waiting.read_bytes() == content
    assert stat.S_IMODE(waiting.stat().st_mode) == 0o600
    assert audit_of(ADMIN, "source_file_submitted")[-1][1] == "done"


@pytest.mark.parametrize("person", [ANALYST_1, MERCHANT_A_USER])
def test_only_an_administrator_may_hand_over_or_list_source_files(desk, person):
    """An analyst and a merchant's user are refused, for handing over and for the list.

    アナリストと加盟店の利用者は、渡すことも、一覧を見ることも断られる。
    """
    db, inbox = desk

    with pytest.raises(AccessDenied):
        source_files.submit(db.app, db.access, person, "payments.csv", table([row(1)]), inbox)
    with pytest.raises(AccessDenied):
        source_files.listing(db.app, db.access, person)
    assert not inbox.exists() or not list(inbox.iterdir())


@pytest.mark.parametrize(
    ("name", "content", "words"),
    [("payments.csv", b"", "empty"), ("tool.exe", b"MZ....", "only .csv")],
)
def test_an_empty_file_or_a_kind_the_desk_does_not_read_is_refused_and_recorded(
    desk, audit_of, name, content, words
):
    """Nothing is written to the inbox, and the refusal is in the audit log.

    受け取り箱には何も書かれず、断ったことは監査ログに残る。
    """
    db, inbox = desk

    with pytest.raises(UploadRejected) as refused:
        source_files.submit(db.app, db.access, ADMIN, name, content, inbox)

    assert words in refused.value.reason.lower()
    assert audit_of(ADMIN, "source_file_submitted")[-1][1] == "denied"
    assert not inbox.exists() or not list(inbox.iterdir())


def test_the_intake_takes_in_transactions_scores_them_at_once_and_deletes_the_file(desk):
    """Two payments are inspected, taken in with tokens, scored in the same round; the file is gone.

    支払い2件を確認し、トークンにして取り込み、同じ回のうちに scoring する。ファイルは消える。
    """
    db, inbox = desk
    taken = hand_over(db, inbox, "payments.csv", table([row(301), row(302)]))

    counts = read_round(db, inbox)
    status, result = row_of(db, taken["file_id"])
    scored = db.owner.execute(
        "SELECT t.txn_id, t.card_token FROM transactions t JOIN scores s USING (txn_id) "
        "WHERE t.txn_id IN ('T0301', 'T0302') ORDER BY t.txn_id"
    ).fetchall()
    db.owner.commit()

    assert counts == {"taken_in": 1} and status == "taken_in"
    assert result["files"][0]["source"] == "transactions_csv" and result["files"][0]["handed_on"] == 2
    assert result["scoring"]["stored"] == 2
    assert result["files"][0]["name"] == "payments.csv"
    assert [found[0] for found in scored] == ["T0301", "T0302"]
    assert all(found[1].startswith("PAN_") for found in scored)
    assert not list(inbox.glob(f"{source_files.PREFIX}*"))


def test_a_refused_file_is_never_taken_in_and_the_same_content_is_taken_in_once(desk):
    """A program in a .csv is refused and deleted; a file sent twice is "seen before" the second time.

    .csv の名前のプログラムは断って消す。2回送ったファイルは、2回目が「前に受け取り済み」。
    """
    db, inbox = desk
    program = hand_over(db, inbox, "run.csv", b"#!/bin/sh\nrm -rf /\n")
    first = hand_over(db, inbox, "payments.csv", table([row(311)]))
    read_round(db, inbox)
    again = hand_over(db, inbox, "payments-again.csv", table([row(311)]))

    read_round(db, inbox)
    refused, why = row_of(db, program["file_id"])
    seen, said = row_of(db, again["file_id"])

    assert refused == "refused" and "program" in why["files"][0]["why"].lower()
    assert row_of(db, first["file_id"])[0] == "taken_in"
    assert seen == "seen_before" and "payments.csv" in said["why"]
    assert not list(inbox.glob(f"{source_files.PREFIX}*"))


def test_the_list_shows_each_file_with_its_outcome_and_never_a_card_number(desk):
    """The list carries counts and kinds of findings; the card numbers of the rows appear nowhere.

    一覧には、数と、見つかったものの種類がある。行のカード番号は、どこにも出ない。
    """
    db, inbox = desk
    content = table([row(321), row(322, Remarks="card " + row(323)[4])])
    hand_over(db, inbox, "payments.csv", content)
    read_round(db, inbox)

    listed = source_files.listing(db.app, db.access, ADMIN)
    db.app.rollback()
    shown = str(listed)

    assert listed[0]["status"] == "taken_in"
    assert row(321)[4] not in shown and row(323)[4] not in shown
