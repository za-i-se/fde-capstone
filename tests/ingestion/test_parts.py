"""The parts of ingestion that need no database: models, readers, mapping and the clear zone.

取り込みの部品のうち、データベースが要らないもの: 型、読み取り、詰め替え、平文の範囲。
"""

import logging
from datetime import UTC, datetime
from decimal import Decimal

import pytest
from pydantic import ValidationError

from riskcopilot.ingestion.clear_zone import IngestionError, in_clear_zone
from riskcopilot.ingestion.mapping import to_complaint, to_dispute_a, to_dispute_b, to_log_event, utc
from riskcopilot.ingestion.readers import CsvReader, EmlFolderReader, JsonLinesReader, XmlReader
from riskcopilot.log_safety import HIDDEN_MARKER, install_log_redaction
from riskcopilot.models import TransactionEvent
from riskcopilot.protection import UnprotectedFieldError

TOKEN = "PAN_aaaaaaaaaaaaaaaa"
TRANSACTION = {
    "txn_id": "T-0000001",
    "occurred_at": datetime(2026, 11, 12, 22, 42, tzinfo=UTC),
    "amount": Decimal("17900.01"),
    "currency": "INR",
    "payment_method": "card",
    "txn_type": "payment",
    "txn_kind": "purchase",
    "customer_ref": "CUST-12345678",
    "merchant_id": "M-20025",
    "channel": "batch",
}


@pytest.fixture
def redacting(monkeypatch):
    """Install the log safety net for one test and restore the normal record factory afterwards.

    テスト1つのあいだだけログの安全網を有効にし、終わったら元のレコードの作り方に戻す。
    """
    import riskcopilot.log_safety as log_safety

    original = logging.getLogRecordFactory()
    monkeypatch.setattr(log_safety, "_installed", False)
    install_log_redaction()
    yield
    logging.setLogRecordFactory(original)


def test_model_accepts_a_token_and_refuses_a_clear_value():
    """A field for a sensitive value takes a token; a clear card number put there is rejected (SCH-05).

    機密の値のための項目は、トークンを受け付ける。そこに平文のカード番号を入れると、拒否される（SCH-05）。
    """
    assert TransactionEvent(**TRANSACTION, card_token=TOKEN).card_token == TOKEN
    with pytest.raises(ValidationError):
        TransactionEvent(**TRANSACTION, card_token="4226059266691076")
    with pytest.raises(ValidationError):
        TransactionEvent(**TRANSACTION, email_token="vedant.doctor62542@mail.example")


def test_model_has_no_place_for_a_card_number_or_a_cvv():
    """There is no field for a full card number, a CVV or an expiry, and an unknown field is an error.

    カード番号の全桁、CVV、有効期限のための項目がない。知らない項目を渡すと、エラーになる。
    """
    names = set(TransactionEvent.model_fields)

    assert {"card_token", "card_bin", "card_last4"} <= names
    assert not {"card_number", "card_cvv", "cvv", "card_expiry"} & names
    with pytest.raises(ValidationError):
        TransactionEvent(**TRANSACTION, card_number="4226059266691076")


def test_two_networks_become_the_same_dispute():
    """Network A (UTC, rupees) and network B (India time, paise, its own states) give one shape.

    ネットワーク A（UTC、ルピー）と B（インド時間、パイサ、独自の状態名）が、同じ形になる。
    """
    from_a = to_dispute_a(
        {
            "dispute_id": "CB-1",
            "txn_id": "T-0000001",
            "reason_code": "C20",
            "reason_description": "Goods or services not received",
            "dispute_amount": "12461.00",
            "currency": "INR",
            "payment_method": "card",
            "account_number": TOKEN,
            "account_number_bin": "422605",
            "account_number_last4": "1076",
            "account_holder_name": "NAM_aaaaaaaaaaaaaaaa",
            "merchant_id": "M-20000",
            "received_at": "2026-11-04T01:24:11Z",
            "due_at": "2026-11-18T01:24:11Z",
            "status": "open",
            "responded_at": "",
        }
    )
    from_b = to_dispute_b(
        {
            "CaseId": "CB-2",
            "AcquirerReference": "T-0000002",
            "Reason": "Merchandise not received",
            "Reason@code": "5201",
            "Amount@currency": "INR",
            "Amount@minorUnits": "1246100",
            "Instrument": TOKEN,
            "Instrument_bin": "422605",
            "Instrument_last4": "1076",
            "Instrument@type": "card",
            "AccountHolder": "NAM_aaaaaaaaaaaaaaaa",
            "MerchantId": "M-20000",
            "Received": "2026-11-04T06:54:11+05:30",
            "RespondBy": "2026-11-18T06:54:11+05:30",
            "State": "PENDING_RESPONSE",
        }
    )

    assert from_a.amount == from_b.amount == Decimal("12461.00")
    assert from_a.received_at == from_b.received_at == datetime(2026, 11, 4, 1, 24, 11, tzinfo=UTC)
    assert from_a.due_at == from_b.due_at
    assert (from_a.status, from_b.status) == ("open", "open")
    assert from_b.due_at_as_received == "2026-11-18T06:54:11+05:30"
    assert from_a.instrument_last4 == from_b.instrument_last4 == "1076"


def test_timestamp_without_a_time_zone_is_refused():
    """A deadline is never guessed: a time without an offset is an error.

    期限を当て推量することはない: 時差のない時刻はエラーになる。
    """
    assert utc("2026-11-04T06:54:11+05:30") == datetime(2026, 11, 4, 1, 24, 11, tzinfo=UTC)
    with pytest.raises(ValueError, match="without a time zone"):
        utc("2026-11-04T06:54:11")


def test_log_event_reads_device_and_ip_from_both_line_shapes():
    """SDK lines and gateway lines nest the device and the IP differently; both give the same fields.

    SDK の行とゲートウェイの行では、端末と IP の入れ子のしかたが違う。どちらも同じ項目になる。
    """
    common = {"event_id": "E-1", "ts": "2026-11-01T00:17:45.099Z", "event": "x"}
    sdk = to_log_event(
        common
        | {
            "source": "device-sdk",
            "device.fingerprint": "DEV_aaaaaaaaaaaaaaaa",
            "network.ip": "IP_aaaaaaaaaaaaaaaa",
            "network.ip_subnet": "NET_aaaaaaaaaaaaaaaa",
            "txn_ref": "T-0000006",
        }
    )
    gateway = to_log_event(
        common
        | {
            "source": "gateway",
            "client.device_fingerprint": "DEV_aaaaaaaaaaaaaaaa",
            "client.ip": "IP_aaaaaaaaaaaaaaaa",
            "client.ip_subnet": "NET_aaaaaaaaaaaaaaaa",
            "txn_id": "T-0000006",
        }
    )

    assert sdk.device_token == gateway.device_token == "DEV_aaaaaaaaaaaaaaaa"
    assert sdk.subnet_token == gateway.subnet_token == "NET_aaaaaaaaaaaaaaaa"
    assert sdk.txn_id == gateway.txn_id == "T-0000006"


def test_complaint_from_mail_and_from_the_export_differ_only_in_format():
    """A complaint becomes a document whose ID is built from its kind and its own ID.

    苦情は文書になり、その ID は種類と元の ID から作られる。
    """
    fields = {"complaint_id": "CMP-1", "received_at": "2026-11-01T00:00:20Z", "body": "safe text"}
    from_export = to_complaint(fields | {"channel": "web_form"})
    from_mail = to_complaint(fields | {"channel": "email"})

    assert from_export.doc_id == from_mail.doc_id == "complaint:CMP-1"
    assert (from_export.format, from_mail.format) == ("text", "eml")


def test_readers_refuse_malformed_items(tmp_path):
    """A CSV row with a missing cell and a JSON line that is not an object are refused.

    セルが足りない CSV の行と、オブジェクトでない JSON の行は、拒否される。
    """
    (tmp_path / "rows.csv").write_text("a,b\n1,2\n3\n", encoding="utf-8")
    rows = list(CsvReader().items(tmp_path / "rows.csv"))

    assert [number for number, _ in rows] == [2, 3]
    assert CsvReader().parse(rows[0][1]) == {"a": "1", "b": "2"}
    with pytest.raises(ValueError, match="number of cells"):
        CsvReader().parse(rows[1][1])
    with pytest.raises(ValueError, match="not a JSON object"):
        JsonLinesReader().parse("[1, 2]")


def test_xml_reader_flattens_elements_and_refuses_entity_tricks(tmp_path):
    """Child text and attributes become one flat record; a file that declares entities is refused.

    子要素の文字と属性は、1つの平らなレコードになる。エンティティを宣言するファイルは拒否される。
    """
    good = tmp_path / "good.xml"
    good.write_text(
        '<File><Chargeback><CaseId>CB-1</CaseId><Reason code="5201">Not received</Reason>'
        '<Amount currency="INR" minorUnits="100" /></Chargeback></File>',
        encoding="utf-8",
    )
    bomb = tmp_path / "bomb.xml"
    bomb.write_text(
        '<?xml version="1.0"?><!DOCTYPE lolz [<!ENTITY lol "lol"><!ENTITY lol2 "&lol;&lol;">]>'
        "<File><Chargeback><CaseId>&lol2;</CaseId></Chargeback></File>",
        encoding="utf-8",
    )
    position, element = next(XmlReader().items(good))

    assert position == 1
    assert XmlReader().parse(element) == {
        "CaseId": "CB-1",
        "Reason": "Not received",
        "Reason@code": "5201",
        "Amount@currency": "INR",
        "Amount@minorUnits": "100",
    }
    with pytest.raises(Exception, match="(?i)entit"):
        list(XmlReader().items(bomb))


def test_mail_is_decoded_before_anything_looks_for_values(out):
    """In the raw mail file a long line is wrapped; the reader returns the decoded, unbroken text.

    メールの生のファイルでは長い行が折り返される。読み取りの部品は、復号した、切れていない文章を返す。
    """
    path = sorted((out / "complaints" / "eml").glob("*.eml"))[0]
    record = EmlFolderReader().parse(path)

    assert record["complaint_id"] == path.stem
    assert record["channel"] == "email"
    assert record["received_at"].endswith("Z")
    assert "@" in record["customer"]["email"]
    assert "=\n" not in record["body"]
    assert record["customer"]["name"] in record["body"]


def test_clear_zone_replaces_an_exception_that_quotes_its_input():
    """The error that leaves the zone has the kind and the position, and nothing of the original.

    範囲から出ていくエラーは、種類と位置を持つ。元の例外のものは、何も持たない。
    """

    def work(hidden):
        """Fail the way a parser does, quoting its input.

        読み取りのライブラリと同じように、入力を引用して失敗する。
        """
        raise ValueError("invalid literal for card: '4226059266691076' of Zephyrine Quillfeather")

    with pytest.raises(IngestionError) as raised:
        in_clear_zone("chargebacks_network_a", 17, work)
    error = raised.value

    assert (error.kind, error.source, error.position) == ("ValueError", "chargebacks_network_a", 17)
    assert str(error) == "ValueError in record 17 of chargebacks_network_a"
    assert error.__context__ is None
    assert error.__cause__ is None
    assert "4226059266691076" not in repr(error) + str(error.args)


def test_clear_zone_lets_the_missing_rule_error_through():
    """A field without a protection rule must stop the file, so that error keeps its type.

    保護の規則のない項目はファイルを止めなければならないので、そのエラーは種類を保ったまま通す。
    """

    def work(hidden):
        """Fail because a field has no protection rule.

        保護の規則のない項目があって失敗する。
        """
        raise UnprotectedFieldError("transactions_csv", "mother_maiden_name")

    with pytest.raises(UnprotectedFieldError):
        in_clear_zone("transactions_csv", 3, work)


def test_values_of_the_record_are_hidden_from_logs_while_it_is_handled(redacting, caplog):
    """A name logged by any code inside the zone is blanked; after the zone it is no longer tracked.

    範囲の中で、どのコードが氏名をログに書いても、伏せられる。範囲を出たあとは、もう追跡しない。
    """
    logger = logging.getLogger("some.library")
    caplog.set_level(logging.DEBUG)

    def work(hidden):
        """Register a name and then log it, as careless code inside the zone might.

        氏名を登録してから、それをログに書く。範囲の中の不注意なコードがやりそうなこと。
        """
        hidden += ["Zephyrine Quillfeather", "Zephyrine", "Quillfeather"]
        logger.debug("parsing record of Zephyrine Quillfeather")
        logger.debug("first name only: zephyrine")
        return "done"

    assert in_clear_zone("complaints_text", 1, work) == "done"
    inside = [record.getMessage() for record in caplog.records]
    logger.debug("Quillfeather is an ordinary word now")

    assert inside == [f"parsing record of {HIDDEN_MARKER}", f"first name only: {HIDDEN_MARKER}"]
    assert caplog.records[-1].getMessage() == "Quillfeather is an ordinary word now"
