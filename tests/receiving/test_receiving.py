"""Receiving a handed-over file: what passed the inspection is taken in, in our shape, once.

The inspection and ingestion have tests of their own. These test what lies between them: that a
stopped row, a refused file and a payment sent a second time never reach ingestion, that a
stranger's columns arrive under our names, and that every file ends in a folder that says what
happened to it.

渡されたファイルの受け取り: 確認を通ったものを、私たちの形で、1回だけ取り込む。

確認と取り込みには、それぞれのテストがある。ここで確かめるのは、そのあいだ: 止めた行・断ったファイル・
二度目に送られた支払いが取り込みに届かないこと、知らない人の列が私たちの名前で届くこと、
どのファイルも、起きたことを表すフォルダーに行き着くこと。
"""

import csv
import io
import json
import uuid
from datetime import UTC, datetime

import psycopg
import pytest
from PIL import Image

from datagen.render import as_pdf
from riskcopilot.ingestion.runner import SOURCES, RunReport, ingest_source
from riskcopilot.protection import Tokenizer
from riskcopilot.protection.tokens import Kind
from riskcopilot.receiving import shape
from riskcopilot.receiving.__main__ import HELD, REFUSED, SEEN, TAKEN, receive_bytes, take_in
from riskcopilot.scoring.model import LinearModel
from riskcopilot.scoring.scorer import Scorer
from riskcopilot.stream import TRANSACTIONS_TOPIC
from riskcopilot.stream.memory import InMemoryBroker
from riskcopilot.worker import GROUP, rebuild_state, run
from tests.inspection.test_inspection import HEADER, pan, row, table

NOW = datetime(2026, 12, 15, 12, 0, tzinfo=UTC)
TOKEN_KEY = b"test-token-key-0123456789abcdef-0123456789"
VAULT_KEY = bytes(range(32))
CHARGEBACKS_A = (
    "dispute_id,txn_id,reason_code,reason_description,dispute_amount,currency,payment_method,account_number,"
    "account_holder_name,merchant_id,received_at,due_at,status,responded_at\n"
)


class Desk:
    """The three things the command is given, as stand-ins that remember what they were asked.

    コマンドに渡す3つのものの代役。何を頼まれたかを覚えている。
    """

    def __init__(self, known: set[str] | None = None) -> None:
        """Start with the IDs that count as stored. / 保存済みとして扱う ID を持って始める。"""
        self.stored = known or set()
        self.admitted: list[shape.Shaped] = []

    def known(self, source: str, ids: list[str]) -> set[str]:
        """Which IDs are stored already. / すでに保存されている ID。"""
        return self.stored & set(ids)

    def admit(self, shaped: shape.Shaped) -> RunReport:
        """Remember what was handed on, and answer like ingestion.

        渡されたものを覚え、取り込みのように答える。
        """
        self.admitted.append(shaped)
        return RunReport(shaped.source, uuid.UUID(int=1), read=len(shaped.ids), inserted=len(shaped.ids))

    def parts(self) -> dict:
        """The arguments of `receive_bytes`. / `receive_bytes` に渡す引数。"""
        return {
            "known": self.known,
            "holder_of": lambda card: f"CARD-{len(card)}",
            "admit": self.admit,
            "now": NOW,
        }


def handed_on(desk: Desk) -> list[dict[str, str]]:
    """The rows of the one file that reached ingestion. / 取り込みに届いた、ただ1つのファイルの行。"""
    assert len(desk.admitted) == 1
    return list(csv.DictReader(io.StringIO(desk.admitted[0].content)))


def test_a_strangers_transactions_reach_ingestion_under_our_names_without_the_stopped_rows():
    """Columns named by somebody else arrive under ours; a formula row and a broken amount do not arrive.

    The card number is handed on as it is, in the column ingestion replaces by a token; what the
    file does not say (payment method, kind of transaction) is filled in and listed.

    ほかの人が名付けた列が、私たちの名前で届く。数式の行と、壊れた金額の行は、届かない。

    カード番号は、取り込みがトークンに置き換える列に、そのまま渡す。ファイルに書いていないもの
    （支払い手段、取引の種類）は補い、補ったことを一覧にする。
    """
    desk = Desk()
    file = table([row(1), row(2, Remarks='=HYPERLINK("http://x")'), row(3, Amt="twelve"), row(4)])

    result = receive_bytes("payments.csv", file, **desk.parts())
    rows = handed_on(desk)

    assert (result.outcome, result.source, result.handed_on) == (TAKEN, shape.TRANSACTIONS, 2)
    assert result.left_out == {shape.STOPPED: 2} and result.stopped_something
    assert [r["txn_id"] for r in rows] == ["T0001", "T0004"] and list(rows[0]) == list(shape.OUR_COLUMNS)
    assert rows[0] | {"card_number": ""} == dict.fromkeys(shape.OUR_COLUMNS, "") | {
        "txn_id": "T0001", "timestamp": "2026-12-01T10:00:00Z", "amount": "250.00", "currency": "INR",
        "payment_method": "card", "txn_type": "payment", "txn_kind": "purchase", "customer_ref": "C001",
        "merchant_id": "M1", "device_fingerprint": "D001",
    }  # fmt: skip
    assert rows[0]["card_number"] == pan("400001")
    assert any("payment method" in line for line in result.assumed)
    assert not any("currency" in line for line in result.assumed)


def test_a_payment_that_is_already_stored_is_not_handed_on_again():
    """A file that repeats stored transactions (a replay) hands on only the new ones and counts the rest.

    保存済みの取引を繰り返すファイル（再送）は、新しいものだけを渡し、知っていた件数を報告する。
    """
    desk = Desk(known={"T0001", "T0003"})

    result = receive_bytes("again.csv", table([row(1), row(2), row(3)]), **desk.parts())

    assert (result.handed_on, result.already_known) == (1, 2)
    assert [r["txn_id"] for r in handed_on(desk)] == ["T0002"]
    assert not result.stopped_something

    everything_known = Desk(known={"T0001"})
    nothing = receive_bytes("again.csv", table([row(1)]), **everything_known.parts())
    assert (nothing.handed_on, nothing.already_known, everything_known.admitted) == (0, 1, [])


def test_a_file_without_customer_and_merchant_gets_a_holder_from_the_card_and_says_so():
    """Without a customer column the holder comes from the card, through the function given; never the number.

    顧客の列がなければ、持ち主はカードから作る。渡された関数を通し、番号そのものは使わない。
    """
    text = io.StringIO()
    writer = csv.writer(text)
    writer.writerow(["id", "date", "amount", "card number"])
    writer.writerow(["A-1", "2026-12-01 10:00", "99.50", pan("411111")])
    writer.writerow(["A-2", "2026-12-01 10:05", "10", ""])
    desk = Desk()

    result = receive_bytes("bare.csv", text.getvalue().encode(), **desk.parts())
    first, second = handed_on(desk)

    assert (first["customer_ref"], first["merchant_id"], first["payment_method"]) == (
        "CARD-16",
        "M-UNKNOWN",
        "card",
    )
    assert (second["customer_ref"], second["payment_method"]) == ("UNKNOWN-A-2", "upi")
    assert pan("411111") not in first["customer_ref"]
    assert {line.split(":")[0] for line in result.assumed} >= {
        "the currency was not given", "the merchant was not given", "the customer was not given",
    }  # fmt: skip


@pytest.mark.parametrize(
    ("name", "content", "word"),
    [
        ("run.csv", b"#!/bin/sh\nrm -rf /\n", "program"),
        ("page.csv", b"<html><script>alert(1)</script></html>", "web page"),
        (
            "cb.xml",
            b'<?xml version="1.0"?><!DOCTYPE x [<!ENTITY a "aaaa">]><ChargebackFile count="1">'
            b"<Chargeback><CaseId>&a;</CaseId></Chargeback></ChargebackFile>",
            "entities",
        ),
    ],
)
def test_a_refused_file_never_reaches_ingestion(name, content, word):
    """A program, a web page or an XML with entities is refused whole; ingestion is not called.

    プログラム、Web ページ、エンティティを定義する XML は、丸ごと断る。取り込みは呼ばれない。
    """
    desk = Desk()

    result = receive_bytes(name, content, **desk.parts())

    assert result.outcome == REFUSED and desk.admitted == []
    assert word.lower() in result.why.lower() and result.stopped_something


def test_chargeback_files_of_both_networks_are_handed_on_in_their_own_format():
    """Network A as CSV without a stopped row; network B as XML, with a count that does not fit reported.

    A chargeback that is stored already is still handed on: the network sends it again when its
    state changed, and ingestion updates it.

    ネットワーク A は、止めた行を除いた CSV で。ネットワーク B は XML で、合わない件数は報告する。

    保存済みの chargeback も、渡す: ネットワークは、状態が変わると同じものをもう一度送り、取り込みが更新する。
    """
    line = (
        "CB-{n},T-000000{n},C20,Goods not received,100.00,INR,card,,,M-20000,"
        "2026-11-04T00:00:00Z,2026-11-11T00:00:00Z,open,\n"
    )
    bad = line.format(n=2).replace("Goods not received", "=cmd|' /C calc'!A0")
    a_file = (CHARGEBACKS_A + line.format(n=1) + bad + line.format(n=3)).encode()
    b_file = (
        b'<ChargebackFile network="CardNet B" count="5"><Chargeback><CaseId>CB-7</CaseId>'
        b'<AcquirerReference>T-0000007</AcquirerReference><Reason code="5101">Unauthorised</Reason>'
        b"</Chargeback><Chargeback><CaseId>CB-8</CaseId><AcquirerReference>T-0000008</AcquirerReference>"
        b'<Reason code="5101">Unauthorised</Reason></Chargeback></ChargebackFile>'
    )
    desk = Desk(known={"CB-1", "CB-7"})

    a = receive_bytes("network_a.csv", a_file, **desk.parts())
    b = receive_bytes("network_b.xml", b_file, **desk.parts())
    a_shaped, b_shaped = desk.admitted

    assert (a.source, a.handed_on, a.left_out, a.already_known) == (
        shape.CHARGEBACKS_A,
        2,
        {shape.STOPPED: 1},
        0,
    )
    assert a_shaped.ids == ["CB-1", "CB-3"] and a_shaped.content.startswith(CHARGEBACKS_A)
    assert "calc" not in a_shaped.content and a_shaped.file_name == "chargebacks_network_a.csv"
    assert (b.source, b_shaped.ids, b_shaped.file_name) == (
        shape.CHARGEBACKS_B,
        ["CB-7", "CB-8"],
        "chargebacks_network_b.xml",
    )
    assert b.assumed == ["the file says it holds 5 records and holds 2"]
    assert 'count="2"' in b_shaped.content


def test_a_table_of_none_of_the_kinds_and_an_image_are_held_and_not_taken_in():
    """A table without IDs, amounts and times, and an image, are set aside; not refused, not ingested.

    Images are a merchant's evidence and are submitted on their dispute.

    ID・金額・日時のない表と、画像は、取り置く。断りもしないし、取り込みもしない。
    画像は加盟店の証拠で、その異議から提出する。
    """
    desk = Desk()
    image = io.BytesIO()
    Image.new("RGB", (40, 20), "white").save(image, format="PNG")

    other = receive_bytes("staff.csv", b"name,team\nA,Risk\n", **desk.parts())
    picture = receive_bytes("receipt.png", image.getvalue(), **desk.parts())

    assert (other.outcome, picture.outcome, desk.admitted) == (HELD, HELD, [])
    assert "evidence" in picture.why and not other.stopped_something


def test_device_logs_and_complaints_in_json_lines_are_handed_on_with_their_own_types():
    """Logs and complaints are told apart by their fields and keep numbers and nested objects as they were.

    ログと苦情は、項目で見分ける。数と、入れ子のオブジェクトは、元のまま渡す。
    """
    desk = Desk()
    logs = "\n".join(
        json.dumps({"event_id": f"E-{n}", "ts": "2026-12-01T09:00:00Z", "source": "gateway",
                    "event": "auth", "latency_ms": 12 + n, "device": {"os": "Android 14"}})
        for n in (1, 2)
    )  # fmt: skip
    complaint = json.dumps(
        {"complaint_id": "CMP-1", "received_at": "2026-12-01T09:00:00Z", "channel": "app_chat",
         "subject": "Charged twice", "body": "I was charged twice for one order."}
    )  # fmt: skip

    got_logs = receive_bytes("gateway.jsonl", logs.encode(), **desk.parts())
    got_complaint = receive_bytes("complaints.jsonl", complaint.encode(), **desk.parts())
    first = [json.loads(line) for line in desk.admitted[0].content.splitlines()]

    assert (got_logs.source, got_logs.handed_on) == (shape.DEVICE_LOGS, 2)
    assert (got_complaint.source, got_complaint.handed_on) == (shape.COMPLAINTS, 1)
    assert first[0]["latency_ms"] == 13 and first[0]["device"] == {"os": "Android 14"}
    assert desk.admitted[1].files() == {"complaints/complaints_text.jsonl": complaint.encode() + b"\n"}


def test_transactions_as_json_or_json_lines_are_handed_on_as_transactions():
    """Payments in a JSON array or in JSON Lines reach ingestion as our transaction file.

    JSON の配列でも JSON Lines でも、支払いは、私たちの取引ファイルとして取り込みに届く。
    """
    desk = Desk()
    rows = [
        {"txn_id": f"TJ{n}", "timestamp": f"2026-12-0{n}T09:00:00Z", "amount": 250.5, "currency": "INR",
         "card_number": pan(f"45{n}"), "customer_ref": f"C{n}", "merchant_id": "M1"}
        for n in (1, 2)
    ]  # fmt: skip

    array = receive_bytes("payments.json", json.dumps(rows).encode(), **desk.parts())
    lines = receive_bytes("payments.jsonl", "\n".join(map(json.dumps, rows)).encode(), **desk.parts())

    assert [(found.source, found.handed_on) for found in (array, lines)] == [(shape.TRANSACTIONS, 2)] * 2


def test_an_email_and_a_text_become_complaints_named_by_their_content():
    """An e-mail goes to the mail reader under a name made from its content; a text becomes one complaint.

    The same mail sent twice has the same name, so it is one complaint.

    メールは、中身から作った名前で、メールの読み手に渡す。文章は、苦情1件になる。
    同じメールを2回送っても、名前は同じなので、苦情は1件。
    """
    desk = Desk()
    mail = (
        b"From: customer@mail.example\r\nTo: care@bank.example\r\nSubject: Refund not received\r\n"
        b"Date: Tue, 01 Dec 2026 09:00:00 +0000\r\n\r\nMy refund has not arrived.\r\n"
    )

    first = receive_bytes("complaint.eml", mail, **desk.parts())
    again = receive_bytes("same-mail.eml", mail, **desk.parts())
    text = receive_bytes("note.txt", b"Card charged twice\nI was charged twice yesterday.", **desk.parts())
    written = json.loads(desk.admitted[2].content)

    assert (first.source, first.outcome) == (shape.COMPLAINTS_EML, TAKEN)
    assert list(desk.admitted[0].files()) == list(desk.admitted[1].files())
    assert list(desk.admitted[0].files())[0].startswith("complaints/eml/EML-")
    assert (text.source, written["subject"], written["channel"]) == (
        shape.COMPLAINTS,
        "Card charged twice",
        "text",
    )
    assert written["complaint_id"].startswith("TXT-") and again.handed_on == 1


def test_a_pdf_becomes_a_policy_with_its_id_from_the_name_or_from_its_content():
    """A PDF named "POL-021 ..." is policy POL-021, the rest its title; another name gets an ID and says so.

    "POL-021 ..." という名前の PDF は、ポリシー POL-021 になり、残りが題になる。
    ほかの名前には ID を作り、そう書く。
    """
    desk = Desk()
    pdf = as_pdf(
        [("title", "Refund limits"), ("para", "Refunds above a limit need an approver.")], "Refund limits"
    )

    named = receive_bytes("POL-021_Refund_limits.pdf", pdf, **desk.parts())
    other = receive_bytes("rules.pdf", pdf, **desk.parts())
    register = desk.admitted[0].content.splitlines()

    assert (named.source, named.outcome) == (shape.POLICIES, TAKEN)
    assert register == ["policy_id,title,file_name", "POL-021,Refund limits,POL-021.pdf"]
    assert desk.admitted[0].files()["policies/POL-021.pdf"] == pdf
    assert desk.admitted[1].ids[0].startswith("POL-") and any("policy ID" in line for line in other.assumed)


def test_every_file_ends_in_the_folder_that_says_what_happened_and_is_read_once(tmp_path):
    """Done, refused and held files leave the inbox; each gets a report; the same content again is not read.

    The report holds what was found and no value of the file: no card number is written to it.

    取り込んだ・断った・取り置いたファイルは、受け取りフォルダーを離れる。それぞれに報告が付く。
    同じ中身がもう一度来ても、読まない。

    報告には、見つけたことを書き、ファイルの値は書かない: カード番号は、報告に書かれない。
    """
    inbox, desk = tmp_path / "inbox", Desk()
    inbox.mkdir()
    (inbox / "payments.csv").write_bytes(table([row(1), row(2)]))
    (inbox / "run.csv").write_bytes(b"#!/bin/sh\necho hi\n")
    (inbox / "staff.csv").write_bytes(b"name,team\nA,Risk\n")
    (inbox / ".hidden").write_bytes(b"left alone")

    first = take_in(inbox, **desk.parts())
    (inbox / "payments-copy.csv").write_bytes(table([row(1), row(2)]))
    second = take_in(inbox, **desk.parts())
    reports = sorted(path.name for path in (inbox / "reports").iterdir())
    written = "".join(path.read_text() for path in (inbox / "reports").iterdir())

    assert sorted((result.name, result.outcome) for result in first) == [
        ("payments.csv", TAKEN), ("run.csv", REFUSED), ("staff.csv", HELD),
    ]  # fmt: skip
    assert [(result.name, result.outcome) for result in second] == [("payments-copy.csv", SEEN)]
    assert "payments.csv" in second[0].why and len(desk.admitted) == 1
    assert sorted(path.name for path in inbox.iterdir() if path.is_file()) == [".hidden", ".received.json"]
    assert (inbox / "done" / "payments.csv").exists() and (inbox / "done" / "payments-copy.csv").exists()
    assert (inbox / "refused" / "run.csv").exists() and (inbox / "held" / "staff.csv").exists()
    assert len(reports) == 4 and all(name.endswith(".json") for name in reports)
    assert pan("400001") not in written and "rows_that_would_enter" in written
    assert json.loads((inbox / ".received.json").read_text())


def test_received_transactions_are_scored_and_stored_with_tokens_and_no_card_number(
    connection, database, tmp_path
):
    """Through the real ingestion and worker: a stranger's rows end as scored transactions, without card data.

    What reaches the stream carries tokens; the card number and the CVV do not. The worker scores
    and stores every row, and the same file again hands nothing on.

    本物の取り込みとワーカーを通す: 知らない人の行が、スコアの付いた取引になる。カードのデータは残らない。

    ストリームに届くものは、トークンを持つ。カード番号と CVV は、届かない。
    ワーカーは、すべての行を scoring して保存する。同じファイルがもう一度来ても、何も渡さない。
    """
    broker = InMemoryBroker()
    producer, tokenizer = broker.producer(), Tokenizer(TOKEN_KEY)
    by_name = {source.name: source for source in SOURCES}
    text = io.StringIO()
    writer = csv.writer(text)
    writer.writerow([*HEADER, "CVV"])
    writer.writerows([[*row(1), "731"], [*row(2), "842"]])

    def admit(shaped: shape.Shaped) -> RunReport:
        """Ingest the shaped file from a folder of the test.

        形をそろえたファイルを、テスト用のフォルダーから取り込む。
        """
        (tmp_path / shaped.file_name).write_text(shaped.content, encoding="utf-8")
        source = by_name[shaped.source]
        return ingest_source(connection, source, tmp_path, tokenizer, VAULT_KEY, None, producer)

    def known(source: str, ids: list[str]) -> set[str]:
        """The IDs the test database holds already. / テスト用のデータベースが、すでに持つ ID。"""
        stored = connection.execute("SELECT txn_id FROM transactions WHERE txn_id = ANY(%s)", (ids,))
        return {found[0] for found in stored}

    parts = {
        "known": known, "admit": admit, "now": NOW,
        "holder_of": lambda card: "CARD-" + tokenizer.token(Kind.PAN, card)[-16:],
    }  # fmt: skip
    result = receive_bytes("payments.csv", text.getvalue().encode(), **parts)
    consumer, events = broker.consumer(TRANSACTIONS_TOPIC, "test"), []
    while (message := consumer.poll(0.1)) is not None:
        events.append(json.loads(message.value))
    published = json.dumps(events)

    assert (result.outcome, result.handed_on) == (TAKEN, 2)
    assert (result.ingestion["read"], result.ingestion["rejected"]) == (2, 0)
    assert [event["txn_id"] for event in events] == ["T0001", "T0002"]
    assert all(event["card_token"].startswith("PAN_") and len(event["card_last4"]) == 4 for event in events)
    assert pan("400001") not in published and pan("400002") not in published
    assert "731" not in published and "842" not in published and "cvv" not in published.lower()

    connection.commit()
    with psycopg.connect(database["app"]) as app:
        state, _ = rebuild_state(app)
        app.rollback()
        scorer = Scorer(LinearModel.load(), state)
        worked = run(broker.consumer(TRANSACTIONS_TOPIC, GROUP), broker.producer(), app, 0, scorer=scorer)
    stored = connection.execute(
        "SELECT t.txn_id, t.card_token, t.card_last4, s.band "
        "FROM transactions t JOIN scores s USING (txn_id) ORDER BY t.txn_id"
    ).fetchall()
    everything = str(connection.execute("SELECT * FROM transactions").fetchall())
    again = receive_bytes("payments.csv", text.getvalue().encode(), **parts)
    endings = [pan("400001")[-4:], pan("400002")[-4:]]

    assert (worked.stored, worked.dead_letters) == (2, 0)
    assert [(found[0], found[2]) for found in stored] == list(zip(["T0001", "T0002"], endings, strict=True))
    assert all(found[1].startswith("PAN_") for found in stored)
    assert {found[3] for found in stored} <= {"none", "review", "high"}
    assert pan("400001") not in everything and pan("400002") not in everything
    assert (again.handed_on, again.already_known) == (0, 2)
