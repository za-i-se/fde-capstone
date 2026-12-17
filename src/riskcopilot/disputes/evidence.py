"""Evidence assembly: what a dispute needs, what is on file, and what else we know.

A dispute's category decides which documents a representment needs (policy POL-001; the list is
in the reference table of reason codes). This module puts side by side

    required     the documents the category calls for
    on file      the merchant's uploads for this dispute that could be read
    missing      required and not on file

and adds what the gateway itself knows: the disputed transaction and its fraud score, how often
the customer bought before, complaints that mention the transaction, the case and ring the
customer belongs to, and what that case found (ADR 0045).

Whether the evidence is sufficient is decided here, by comparing two lists. A language model is
never asked that question: if a required document is missing, no representment is drafted, and
the answer names what is missing (DSP-04).

Everything returned is protected data: tokens, masks, IDs and protected text.

証拠集め: 異議に何が必要で、何が届いていて、ほかに何が分かっているか。

反論に必要な文書は、異議の種類で決まる（ポリシー POL-001。一覧は、理由コードの参照データにある）。
このモジュールは、required（その種類が求める文書）、on file（この異議について加盟店がアップロードし、
読み取れたもの）、missing（必要なのに届いていないもの）を並べる。

そこに、ゲートウェイ自身が知っていることを足す: 異議の対象の取引とその不正スコア、その顧客が
それまでに何回買ったか、その取引に触れている苦情、その顧客が属するケースと不正グループ、
そのケースが確かめたこと（ADR 0045）。

証拠が足りるかどうかは、ここで、2つの一覧を比べて決める。言語モデルに、その問いを尋ねることはない:
必要な文書が欠けていれば、反論は下書きせず、何が欠けているかを答える（DSP-04）。

返すものは、すべて保護したデータ: トークン、マスク、ID、保護した文章。
"""

from dataclasses import dataclass, field
from datetime import datetime
from decimal import Decimal

import psycopg
from psycopg.rows import dict_row

from riskcopilot.disputes import customer_case

# The first line of each kind of evidence document, used to cross-check what the merchant declared.
# 証拠の文書の種類ごとの、1行目。加盟店の申告と突き合わせるのに使う。
TITLES = {
    "order_confirmation": ("order confirmation",),
    "delivery_proof": ("proof of delivery", "proof of service delivery"),
    "customer_history": ("customer account record",),
    "merchant_notes": ("merchant support notes",),
}


@dataclass(frozen=True)
class EvidenceDocument:
    """One uploaded document of a dispute, as stored: protected text, how it was read, what it claims to be.

    異議にアップロードされた文書1件。保存されているとおり: 保護した文章、読み取りの方法、申告された種類。
    """

    doc_id: str
    declared_type: str
    format: str
    extraction: str
    body: str

    @property
    def title_matches(self) -> bool:
        """Whether the document's first line fits the type the merchant declared.

        文書の1行目が、加盟店の申告した種類と合っているかどうか。
        """
        first_line = self.body.strip().split("\n", 1)[0].strip().lower()
        return first_line in TITLES.get(self.declared_type, ())


@dataclass
class EvidencePack:
    """Everything assembled for one dispute.

    `sufficient` is True when no required document is missing. `notes` lists what an analyst
    should know before relying on the pack (a document read by OCR, a title that does not fit).

    異議1件のために集めたものすべて。

    `sufficient` は、必要な文書が1つも欠けていないときに True。`notes` には、この一式に頼る前に
    アナリストが知っておくべきこと（OCR で読んだ文書、種類と合わない題名）が並ぶ。
    """

    dispute_id: str
    found: bool
    network: str = ""
    reason_code: str = ""
    reason_text: str = ""
    category: str = "unknown"
    status: str = ""
    amount: Decimal | None = None
    currency: str = ""
    received_at: datetime | None = None
    due_at: datetime | None = None
    merchant_id: str = ""
    merchant_name: str = ""
    txn_id: str = ""
    required: tuple[str, ...] = ()
    documents: list[EvidenceDocument] = field(default_factory=list)
    transaction: dict | None = None
    customer_history: dict = field(default_factory=dict)
    complaints: list[str] = field(default_factory=list)
    case_id: int | None = None
    ring_id: str | None = None
    # What the customer's fraud case found (`customer_case.verdicts`); None when there is no case.
    # 顧客の fraud case が確かめたこと（`customer_case.verdicts`）。case がなければ None。
    customer_case: dict | None = None
    notes: list[str] = field(default_factory=list)

    @property
    def on_file(self) -> tuple[str, ...]:
        """The required and other document types that were uploaded and could be read.

        アップロードされ、読み取れた文書の種類。
        """
        return tuple(sorted({d.declared_type for d in self.documents if d.extraction != "unreadable"}))

    @property
    def missing(self) -> tuple[str, ...]:
        """The required document types that are not on file, in the order the category lists them.

        必要なのに届いていない文書の種類。その異議の種類が挙げている順番で返す。
        """
        return tuple(name for name in self.required if name not in self.on_file)

    @property
    def sufficient(self) -> bool:
        """Whether a representment may be drafted: the dispute is known and nothing required is missing.

        反論を下書きしてよいかどうか: 異議が分かっていて、必要なものが何も欠けていない。
        """
        return self.found and bool(self.required) and not self.missing


def assemble(connection: psycopg.Connection, dispute_id: str) -> EvidencePack:
    """Assemble the evidence pack of one dispute.

    In: a connection and a dispute ID. Out: an `EvidencePack`; for an unknown ID, a pack with
    `found` False and nothing else, so that the caller can say so instead of guessing.

    異議1件の証拠の一式を集める。

    入力: 接続と、異議の ID。出力: `EvidencePack`。知らない ID に対しては、`found` が False で、
    ほかに何も入っていない一式を返す。呼び出し側が、推測せずに「分からない」と言えるようにするため。
    """
    with connection.cursor(row_factory=dict_row) as cursor:
        dispute = cursor.execute(
            "SELECT d.*, r.category, r.required_evidence, m.legal_name FROM disputes d "
            "LEFT JOIN reason_codes r ON r.network = d.network AND r.reason_code = d.reason_code "
            "LEFT JOIN merchants m ON m.merchant_id = d.merchant_id WHERE d.dispute_id = %s",
            (dispute_id,),
        ).fetchone()
        if dispute is None:
            return EvidencePack(dispute_id, found=False)
        pack = EvidencePack(
            dispute_id,
            found=True,
            network=dispute["network"],
            reason_code=dispute["reason_code"],
            reason_text=dispute["reason_text"] or "",
            category=dispute["category"] or "unknown",
            status=dispute["status"],
            amount=dispute["amount"],
            currency=dispute["currency"],
            received_at=dispute["received_at"],
            due_at=dispute["due_at"],
            merchant_id=dispute["merchant_id"],
            merchant_name=dispute["legal_name"] or "",
            txn_id=dispute["txn_id"],
            required=tuple(dispute["required_evidence"] or ()),
        )
        if not pack.required:
            pack.notes.append(
                "The reason code is not in the reference table; the required evidence is unknown."
            )
        uploads = cursor.execute(
            "SELECT doc_id, declared_type, format, extraction, body FROM documents "
            "WHERE kind = 'evidence' AND dispute_id = %s ORDER BY declared_type, doc_id",
            (dispute_id,),
        ).fetchall()
        pack.documents = [EvidenceDocument(**row) for row in uploads]
        for document in pack.documents:
            if document.extraction == "unreadable":
                pack.notes.append(f"{document.doc_id} is an image that could not be read; it is not counted.")
            elif document.extraction == "ocr":
                pack.notes.append(f"{document.doc_id} was read by OCR; check it against the original image.")
            if document.extraction != "unreadable" and not document.title_matches:
                pack.notes.append(
                    f"{document.doc_id} does not look like the declared {document.declared_type}."
                )

        txn = cursor.execute(
            "SELECT t.txn_id, t.occurred_at, t.amount, t.currency, t.payment_method, t.txn_kind, "
            "t.customer_ref, t.card_bin, t.card_last4, s.score, s.band, s.reason_codes "
            "FROM transactions t LEFT JOIN scores s USING (txn_id) WHERE t.txn_id = %s",
            (pack.txn_id,),
        ).fetchone()
        pack.transaction = txn
        if txn is None:
            pack.notes.append("The disputed transaction is not in the transaction store.")
            return pack
        if txn["amount"] != pack.amount:
            pack.notes.append("The disputed amount differs from the amount of the transaction.")
        pack.customer_history = cursor.execute(
            "SELECT count(*) FILTER (WHERE txn_kind = 'purchase') AS earlier_purchases, "
            "count(*) FILTER (WHERE txn_kind = 'purchase' AND merchant_id = %(merchant)s) "
            "AS earlier_purchases_at_this_merchant, "
            "count(*) FILTER (WHERE txn_kind = 'refund') AS earlier_refunds, "
            "min(occurred_at) AS customer_since "
            "FROM transactions WHERE customer_ref = %(customer)s AND occurred_at < %(at)s",
            {"merchant": pack.merchant_id, "customer": txn["customer_ref"], "at": txn["occurred_at"]},
        ).fetchone()
        pack.complaints = [
            row["doc_id"]
            for row in cursor.execute(
                "SELECT DISTINCT doc_id FROM complaint_references "
                "WHERE reference IN (%(txn)s, %(dispute)s) ORDER BY doc_id",
                {"txn": pack.txn_id, "dispute": dispute_id},
            )
        ]
    case = customer_case.verdicts(connection, [dispute_id]).get(dispute_id)
    if case:
        pack.case_id, pack.ring_id, pack.customer_case = case["case_id"], case["ring_id"], case
    return pack
