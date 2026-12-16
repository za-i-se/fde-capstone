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

import json
import stat

import pytest

from datagen.render import as_pdf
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


def test_logs_complaints_and_a_policy_are_taken_in_and_complaints_and_policies_become_searchable(desk):
    """Device logs, an e-mail complaint and a policy PDF go through the real ingestion in one round.

    The logs are stored as events; the complaint and the policy are documents, cut into passages
    for search at once (keyword search; the vectors wait for `make index` when there is no index).

    端末のログ、メールの苦情、ポリシーの PDF が、1回で本物の取り込みを通る。
    ログはイベントとして保存される。苦情とポリシーは文書になり、すぐ検索用の断片に分けられる
    （キーワード検索。索引がなければ、ベクトルは `make index` を待つ）。
    """
    db, inbox = desk
    logs = "\n".join(
        json.dumps({"event_id": f"E-SF-{n}", "ts": "2026-12-01T09:00:00Z", "source": "gateway",
                    "event": "auth_declined", "level": "warn", "latency_ms": 40 + n})
        for n in (1, 2)
    ).encode()  # fmt: skip
    mail = (
        b"From: customer@mail.example\r\nTo: care@bank.example\r\nSubject: Refund not received\r\n"
        b"Date: Tue, 01 Dec 2026 09:00:00 +0000\r\n\r\nThe refund for my order has not arrived.\r\n"
    )
    # The house format of a policy: six header lines, then sections.
    # 自社のポリシーの書式: 6行のヘッダー、次に節。
    pdf = as_pdf(
        [("title", "Test policy"), ("para", "Policy ID: POL-077"), ("para", "Version: 1.0"),
         ("para", "Effective from: 2026-12-01"), ("para", "Owner: Risk Operations"),
         ("para", "Applies to: Analysts and approvers"), ("heading", "Refund approval"),
         ("para", "A refund above the limit needs one approver before it is paid to the customer.")],
        "Test policy",
    )  # fmt: skip
    handed = [
        hand_over(db, inbox, "gateway.jsonl", logs),
        hand_over(db, inbox, "complaint.eml", mail),
        hand_over(db, inbox, "POL-077_Test_policy.pdf", pdf),
    ]
    try:
        counts = read_round(db, inbox)
        rows = [row_of(db, taken["file_id"]) for taken in handed]
        events = db.owner.execute("SELECT count(*) FROM log_events WHERE event_id LIKE 'E-SF-%'").fetchone()[
            0
        ]
        documents = db.owner.execute(
            "SELECT d.doc_id, count(c.chunk_id) FROM documents d LEFT JOIN chunks c USING (doc_id) "
            "WHERE d.doc_id = 'policy:POL-077' OR d.doc_id LIKE 'complaint:EML-%' "
            "GROUP BY d.doc_id ORDER BY 1"
        ).fetchall()
        db.owner.commit()

        assert counts == {"taken_in": 3} and [status for status, _ in rows] == ["taken_in"] * 3
        assert events == 2
        assert [doc_id.split(":")[0] for doc_id, _ in documents] == ["complaint", "policy"]
        assert all(passages > 0 for _, passages in documents), (
            documents,
            rows[1][1].get("search"),
            rows[2][1].get("search"),
        )
        assert rows[2][1]["search"]["chunks_added"] > 0 and rows[2][1]["search"]["vectors"] is False
        assert rows[0][1]["files"][0]["source"] == "device_gateway_logs"
    finally:
        db.owner.rollback()
        db.owner.execute("DELETE FROM log_events WHERE event_id LIKE 'E-SF-%'")
        db.owner.execute(
            "DELETE FROM documents WHERE doc_id = 'policy:POL-077' OR doc_id LIKE 'complaint:EML-%'"
        )
        db.owner.commit()


def test_a_file_that_breaks_its_reader_is_marked_failed_and_the_files_after_it_are_still_read(
    desk, monkeypatch
):
    """One file whose reading raises is marked failed and deleted; the intake goes on to the next file.

    Finding 2 of docs/vuln/report.md: an error while one file was read used to end the intake, so
    every file after it, and every merchant's evidence, waited in the inbox in clear.

    読むとエラーになるファイル1つは、failed にして消す。intake は、次のファイルに進む。
    docs/vuln/report.md の指摘 2: ファイル1つを読んでいる最中のエラーが intake を終わらせ、そのあとの
    ファイルも、加盟店の証拠も、平文のまま受け取り箱で待つことになっていた。
    """
    from riskcopilot.receiving import console

    db, inbox = desk
    bad = hand_over(db, inbox, "events.json", b'{"a": 1}')
    good = hand_over(db, inbox, "payments.csv", table([row(1), row(2)]))
    reading = console.receive_file

    def breaks_on_the_first(path, **parts):
        """Raise for the first file as an exhausted reader would. / 1つ目のファイルで、エラーを起こす。"""
        if bad["file_id"] in path.name:
            raise RecursionError("maximum recursion depth exceeded")
        return reading(path, **parts)

    monkeypatch.setattr(console, "receive_file", breaks_on_the_first)

    counts = read_round(db, inbox)

    assert counts == {"failed": 1, "taken_in": 1}
    assert (
        row_of(db, bad["file_id"])[0] == "failed" and "RecursionError" in row_of(db, bad["file_id"])[1]["why"]
    )
    assert row_of(db, good["file_id"])[0] == "taken_in"
    assert list(inbox.iterdir()) == []


def test_with_a_stream_the_intake_publishes_transactions_and_the_worker_scores_them(desk):
    """With a stream, two payments are published and not scored by the intake; the worker scores them.

    The file's row says how many events were published (ADR 0043).

    ストリームがあると、支払い2件はストリームに出され、intake は scoring しない。scoring するのは worker。
    ファイルの行には、出したイベントの数が書かれる（ADR 0043）。
    """
    from riskcopilot.receiving import console
    from riskcopilot.stream.memory import InMemoryBroker

    db, inbox = desk
    broker = InMemoryBroker()
    taken = hand_over(db, inbox, "payments.csv", table([row(331), row(332)]))
    stored = "SELECT count(*) FROM scores WHERE txn_id IN ('T0331', 'T0332')"

    counts = take_in_source_files(
        db.owner, inbox, Tokenizer(TOKEN_KEY), VAULT_KEY, None, db.conninfo, stream=broker.producer()
    )
    status, result = row_of(db, taken["file_id"])
    before = db.owner.execute(stored).fetchone()[0]
    db.owner.commit()
    worked = console._score(broker, db.conninfo)
    after = db.owner.execute(stored).fetchone()[0]
    db.owner.commit()

    assert counts == {"taken_in": 1} and status == "taken_in"
    assert result["scoring"] == {"published": 2}
    assert before == 0
    assert worked["stored"] == 2 and after == 2
    assert not list(inbox.glob(f"{source_files.PREFIX}*"))


def test_a_stream_that_does_not_answer_fails_that_file_and_the_intake_goes_on(desk):
    """When the broker acknowledges nothing, the file is not reported as published, and the next file is read.

    ブローカーが何も確認しないとき、そのファイルを「出した」とは報告しない。次のファイルは読む。
    """

    class Silent:
        """A producer whose broker never acknowledges. / ブローカーが確認を返さない producer。"""

        def publish(self, topic, key, value, headers=None) -> None:
            """Accept the event and do nothing. / イベントを受け取り、何もしない。"""

        def flush(self) -> None:
            """Fail as the Kafka producer does. / Kafka の producer と同じように失敗する。"""
            raise RuntimeError("2 messages were not acknowledged by the broker")

    db, inbox = desk
    lost = hand_over(db, inbox, "payments.csv", table([row(341), row(342)]))
    note = hand_over(db, inbox, "note.txt", b"I was charged twice for one order and want my money back.")

    counts = take_in_source_files(
        db.owner, inbox, Tokenizer(TOKEN_KEY), VAULT_KEY, None, db.conninfo, stream=Silent()
    )
    status, result = row_of(db, lost["file_id"])
    stored = db.owner.execute(
        "SELECT count(*) FROM transactions WHERE txn_id IN ('T0341', 'T0342')"
    ).fetchone()[0]
    db.owner.commit()

    assert counts == {"failed": 1, "taken_in": 1}
    assert status == "failed" and "event stream" in result["why"] and "scoring" not in result
    assert stored == 0
    assert row_of(db, note["file_id"])[0] == "taken_in"
    assert list(inbox.iterdir()) == []


def test_on_a_real_broker_the_handed_over_transactions_arrive_on_the_topic(desk, bootstrap, monkeypatch):
    """Through the real Kafka producer, two payments are acknowledged and can be read from the topic.

    本物の Kafka の producer を通して、支払い2件が確認され、トピックから読める。
    """
    import secrets

    from riskcopilot.ingestion import runner
    from riskcopilot.stream.kafka import KafkaConsumer, KafkaProducer, ensure_topics

    db, inbox = desk
    topic = f"test.source-files-{secrets.token_hex(3)}"
    monkeypatch.setattr(runner, "TRANSACTIONS_TOPIC", topic)
    ensure_topics(bootstrap, [topic])
    taken = hand_over(db, inbox, "payments.csv", table([row(351), row(352)]))

    counts = take_in_source_files(
        db.owner, inbox, Tokenizer(TOKEN_KEY), VAULT_KEY, None, db.conninfo, stream=KafkaProducer(bootstrap)
    )
    consumer = KafkaConsumer(bootstrap, topic, f"test-{secrets.token_hex(3)}")
    try:
        arrived = [message for message in (consumer.poll(10), consumer.poll(10)) if message]
    finally:
        consumer.close()

    assert counts == {"taken_in": 1}
    assert row_of(db, taken["file_id"])[1]["scoring"] == {"published": 2}
    assert len(arrived) == 2 and all(b"PAN_" in message.value for message in arrived)
    assert not any(row(351)[4].encode() in message.value for message in arrived)
