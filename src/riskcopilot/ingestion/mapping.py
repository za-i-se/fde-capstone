"""Mapping: put the fields of a protected record into a common model.

Each source has its own field names, time zone and units. The functions here bring them to the
one shape of `riskcopilot.models`. Their input is the flat dict that `Protector.protect` returns,
so they only ever see tokens, masks' companions (BIN, last four, subnet token) and plain fields.

詰め替え: 保護したレコードの項目を、共通の型に入れる。

ソースごとに、項目名も、時刻の基準も、単位も違う。ここの関数が、それを `riskcopilot.models` の
1つの形にそろえる。入力は `Protector.protect` が返す平らな辞書なので、扱うのは、トークン、
その横の部分（BIN、下4桁、サブネットトークン）、ふつうの項目だけ。
"""

from datetime import UTC, datetime
from decimal import Decimal

from riskcopilot.models import Dispute, Document, LogEvent, Merchant, ReasonCode

# Network B reports a state of its own; this is how it maps to our four statuses.
# ネットワーク B は独自の状態名で報告する。こちらの4つの状態との対応。
NETWORK_B_STATUS = {
    "PENDING_RESPONSE": "open",
    "REPRESENTED": "responded",
    "CLOSED_MERCHANT_FAVOUR": "won",
    "CLOSED_ISSUER_FAVOUR": "lost",
}


def utc(text: str) -> datetime:
    """A timestamp with an offset, as a UTC time. Example: "2026-11-04T06:54:11+05:30" -> 01:24:11 UTC.

    A timestamp without an offset is refused: guessing its time zone would move a deadline.

    時差つきの時刻を UTC にする。例: "2026-11-04T06:54:11+05:30" → UTC の 01:24:11。

    時差のない時刻は拒否する。時刻の基準を当て推量すると、期限がずれるため。
    """
    moment = datetime.fromisoformat(text)
    if moment.tzinfo is None:
        raise ValueError("timestamp without a time zone")
    return moment.astimezone(UTC)


def blank_to_none(value):
    """An empty string as None; anything else unchanged.

    空の文字列は None に、それ以外はそのまま返す。
    """
    return None if value == "" else value


def to_dispute_a(fields: dict) -> Dispute:
    """A row of network A's CSV (UTC, amounts in rupees) as a dispute.

    ネットワーク A の CSV の行（UTC、金額はルピー）を、異議にする。
    """
    return Dispute(
        dispute_id=fields["dispute_id"],
        network="A",
        txn_id=fields["txn_id"],
        reason_code=fields["reason_code"],
        reason_text=blank_to_none(fields.get("reason_description")),
        amount=Decimal(fields["dispute_amount"]),
        currency=fields["currency"],
        payment_method=blank_to_none(fields.get("payment_method")),
        instrument_token=blank_to_none(fields.get("account_number")),
        instrument_bin=fields.get("account_number_bin"),
        instrument_last4=fields.get("account_number_last4"),
        holder_name_token=blank_to_none(fields.get("account_holder_name")),
        merchant_id=fields["merchant_id"],
        received_at=utc(fields["received_at"]),
        due_at=utc(fields["due_at"]),
        status=fields["status"],
        responded_at=utc(fields["responded_at"]) if fields.get("responded_at") else None,
        due_at_as_received=fields["due_at"],
    )


def to_dispute_b(fields: dict) -> Dispute:
    """A <Chargeback> of network B's XML (India time, amounts in paise, its own states) as a dispute.

    ネットワーク B の XML の <Chargeback>（インド時間、金額はパイサ、独自の状態名）を、異議にする。
    """
    return Dispute(
        dispute_id=fields["CaseId"],
        network="B",
        txn_id=fields["AcquirerReference"],
        reason_code=fields["Reason@code"],
        reason_text=fields.get("Reason"),
        amount=Decimal(fields["Amount@minorUnits"]) / 100,
        currency=fields["Amount@currency"],
        payment_method=fields.get("Instrument@type"),
        instrument_token=fields.get("Instrument"),
        instrument_bin=fields.get("Instrument_bin"),
        instrument_last4=fields.get("Instrument_last4"),
        holder_name_token=fields.get("AccountHolder"),
        merchant_id=fields["MerchantId"],
        received_at=utc(fields["Received"]),
        due_at=utc(fields["RespondBy"]),
        status=NETWORK_B_STATUS[fields["State"]],
        responded_at=utc(fields["RespondedAt"]) if fields.get("RespondedAt") else None,
        due_at_as_received=fields["RespondBy"],
    )


def to_log_event(fields: dict) -> LogEvent:
    """One log line as a log event. Device and IP sit under different names in SDK and gateway lines.

    ログ1行を、ログのイベントにする。端末と IP は、SDK の行とゲートウェイの行で別の名前の下にある。
    """
    return LogEvent(
        event_id=fields["event_id"],
        occurred_at=utc(fields["ts"]),
        source=fields["source"],
        event=fields["event"],
        level=fields.get("level"),
        customer_ref=fields.get("customer_ref"),
        txn_id=fields.get("txn_id") or fields.get("txn_ref"),
        merchant_id=fields.get("merchant_id"),
        method=fields.get("method"),
        response_code=fields.get("response_code"),
        latency_ms=fields.get("latency_ms"),
        host=fields.get("host"),
        program=fields.get("program"),
        device_token=fields.get("device.fingerprint") or fields.get("client.device_fingerprint"),
        device_os=fields.get("device.os"),
        app_version=fields.get("device.app_version"),
        ip_token=fields.get("network.ip") or fields.get("client.ip"),
        subnet_token=fields.get("network.ip_subnet") or fields.get("client.ip_subnet"),
        email_token=fields.get("username"),
        card_bin=fields.get("card.bin"),
        card_last4=fields.get("card.last4"),
        message=fields.get("message"),
    )


def to_complaint(fields: dict) -> Document:
    """A complaint, from the support-desk export or from a mail file, as a document.

    苦情（サポート窓口のエクスポート、またはメールのファイル）を、文書にする。
    """
    return Document(
        doc_id=f"complaint:{fields['complaint_id']}",
        kind="complaint",
        source_id=fields["complaint_id"],
        format="eml" if fields.get("channel") == "email" else "text",
        received_at=utc(fields["received_at"]),
        channel=fields.get("channel"),
        sender_name_token=blank_to_none(fields.get("customer.name")),
        sender_email_token=blank_to_none(fields.get("customer.email")),
        sender_phone_token=blank_to_none(fields.get("customer.phone")),
        subject=fields.get("subject"),
        body=fields["body"],
    )


def to_merchant(fields: dict) -> Merchant:
    """A row of the merchant list as a merchant.

    加盟店の一覧の行を、加盟店にする。
    """
    return Merchant(
        merchant_id=fields["merchant_id"],
        legal_name=fields["legal_name"],
        category=blank_to_none(fields.get("category")),
        city=blank_to_none(fields.get("city")),
        onboarded_on=blank_to_none(fields.get("onboarded_on")),
        settlement_account_token=blank_to_none(fields.get("settlement_account")),
        settlement_ifsc_token=blank_to_none(fields.get("settlement_ifsc")),
        settlement_bank_code=fields.get("settlement_ifsc_bank"),
    )


def to_reason_code(fields: dict) -> ReasonCode:
    """A row of the reason code table as a reason code (the evidence list is split at ";").

    理由コードの表の行を、理由コードにする（証拠のリストは ";" で分ける）。
    """
    return ReasonCode(
        network=fields["network"],
        reason_code=fields["reason_code"],
        category=fields["category"],
        description=fields["description"],
        response_days=int(fields["response_days"]),
        required_evidence=[name for name in fields["required_evidence"].split(";") if name],
    )
