"""The common models: what every source looks like after protection (ING-11).

Six sources arrive in six shapes. After reading and protecting, each record is put into one of
these models, and only these models are stored or put on the stream.

A model cannot hold a clear sensitive value:
  - there is no field for one (a transaction has `card_token`, `card_bin` and `card_last4`, and no
    `card_number`);
  - every field that stands for a sensitive value has the type `Token`, which accepts only the
    shape of a token ("PAN_k4zq7n2m5x3wc6ta"). A clear value put there by mistake is rejected.

Times are in UTC and amounts are decimals, whatever the source wrote.

共通の型: 保護したあと、どのソースもこの形になる（ING-11）。

6つのソースは6つの形で届く。読んで保護したあと、レコードはこのどれかの型に入れる。
保存したりストリームに出したりするのは、この型だけ。

この型は、平文の機密の値を持てない:
  - そのための項目がない（取引には `card_token`・`card_bin`・`card_last4` があり、`card_number` はない）
  - 機密の値を表す項目はすべて `Token` 型で、トークンの形（"PAN_k4zq7n2m5x3wc6ta"）しか受け付けない。
    間違えて平文の値を入れても、拒否される

時刻は UTC、金額は 10 進数。ソースがどう書いていても、ここでそろえる。
"""

from datetime import date, datetime
from decimal import Decimal
from typing import Annotated, Literal

from pydantic import AwareDatetime, BaseModel, ConfigDict, StringConstraints

# A token: a kind prefix, an underscore and 16 base32 characters (see protection/tokens.py).
# トークン: 種類の接頭辞、アンダースコア、base32 の 16 文字（protection/tokens.py を参照）。
Token = Annotated[str, StringConstraints(pattern=r"^[A-Z]{2,3}_[a-z2-7]{16}$")]
PaymentMethod = Literal["card", "upi", "wallet", "netbanking"]
DisputeStatus = Literal["open", "responded", "won", "lost"]


class Model(BaseModel):
    """The base of the common models: unknown fields are an error and a model cannot be changed.

    共通の型の土台: 知らない項目はエラーになり、作ったあとは変更できない。
    """

    model_config = ConfigDict(extra="forbid", frozen=True)


class TransactionEvent(Model):
    """One transaction, from the batch CSV or from the streaming JSON (SCH-01 to SCH-07).

    取引1件。バッチの CSV からでも、ストリーミングの JSON からでも、この形になる（SCH-01〜07）。
    """

    txn_id: str
    occurred_at: AwareDatetime
    amount: Decimal
    currency: str
    payment_method: PaymentMethod
    txn_type: str
    txn_kind: Literal["purchase", "refund"]
    refund_of: str | None = None
    card_token: Token | None = None
    card_bin: str | None = None
    card_last4: str | None = None
    upi_token: Token | None = None
    wallet_token: Token | None = None
    account_token: Token | None = None
    ifsc_token: Token | None = None
    bank_code: str | None = None
    customer_ref: str
    name_token: Token | None = None
    email_token: Token | None = None
    phone_token: Token | None = None
    merchant_id: str
    device_token: Token | None = None
    ip_token: Token | None = None
    subnet_token: Token | None = None
    beneficiary_token: Token | None = None
    beneficiary_ifsc_token: Token | None = None
    beneficiary_bank_code: str | None = None
    # Family tokens: shared by look-alike devices, email addresses and phone numbers (see tokens.py).
    # 系列トークン: 似た端末・メールアドレス・電話番号が共有する（tokens.py を参照）。
    device_family_token: Token | None = None
    email_stem_token: Token | None = None
    phone_block_token: Token | None = None
    channel: Literal["batch", "stream"]


class Dispute(Model):
    """One chargeback, from either card network (SCH-10 to SCH-15).

    チャージバック1件。どちらのカードネットワークからでも、この形になる（SCH-10〜15）。
    """

    dispute_id: str
    network: Literal["A", "B"]
    txn_id: str
    reason_code: str
    reason_text: str | None = None
    amount: Decimal
    currency: str
    payment_method: PaymentMethod | None = None
    instrument_token: Token | None = None
    instrument_bin: str | None = None
    instrument_last4: str | None = None
    holder_name_token: Token | None = None
    merchant_id: str
    received_at: AwareDatetime
    due_at: AwareDatetime
    status: DisputeStatus
    responded_at: AwareDatetime | None = None
    due_at_as_received: str


class LogEvent(Model):
    """One line of the device and gateway logs.

    端末・ゲートウェイのログ1行。
    """

    event_id: str
    occurred_at: AwareDatetime
    source: str
    event: str
    level: str | None = None
    customer_ref: str | None = None
    txn_id: str | None = None
    merchant_id: str | None = None
    method: str | None = None
    response_code: str | None = None
    latency_ms: int | None = None
    host: str | None = None
    program: str | None = None
    device_token: Token | None = None
    device_os: str | None = None
    app_version: str | None = None
    ip_token: Token | None = None
    subnet_token: Token | None = None
    email_token: Token | None = None
    card_bin: str | None = None
    card_last4: str | None = None
    message: str | None = None


class Document(Model):
    """One document: a complaint, an email, a piece of merchant evidence or a policy.

    `body` and `subject` are protected text. `doc_id` is the kind and the source's own ID.

    文書1件: 苦情、メール、加盟店の証拠、ポリシー。

    `body` と `subject` は保護した文章。`doc_id` は、種類とソース自身の ID をつないだもの。
    """

    doc_id: str
    kind: Literal["complaint", "evidence", "policy"]
    source_id: str
    format: Literal["text", "eml", "pdf", "image"]
    received_at: datetime | None = None
    channel: str | None = None
    sender_name_token: Token | None = None
    sender_email_token: Token | None = None
    sender_phone_token: Token | None = None
    subject: str | None = None
    body: str
    dispute_id: str | None = None
    merchant_id: str | None = None
    declared_type: str | None = None
    extraction: Literal["direct", "mime", "pdf", "ocr", "unreadable"] = "direct"


class Merchant(Model):
    """A merchant profile (reference data).

    加盟店のプロフィール（参照データ）。
    """

    merchant_id: str
    legal_name: str
    category: str | None = None
    city: str | None = None
    onboarded_on: date | None = None
    settlement_account_token: Token | None = None
    settlement_ifsc_token: Token | None = None
    settlement_bank_code: str | None = None


class ReasonCode(Model):
    """A network's reason code with our dispute category, the days to respond and the evidence it needs.

    ネットワークの理由コードと、こちらの異議の種類、回答までの日数、必要な証拠。
    """

    network: Literal["A", "B"]
    reason_code: str
    category: str
    description: str
    response_days: int
    required_evidence: list[str]
