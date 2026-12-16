"""Bringing the rows that passed the inspection into the shape ingestion reads.

A stranger's file has its own column names and leaves things out. Here the columns the inspection
understood are written under our names, rows it stopped are left out, and what the file does not
say is filled in with a stated value: never silently.

Three kinds of file are taken in: transactions (any column names), and the chargeback files of
the two card networks (their own formats, read as they are).

確認を通った行を、取り込みが読める形にそろえる。

知らない人のファイルは、列の名前が違い、欠けている項目もある。ここでは、確認が理解した列を私たちの名前で書き、
確認が止めた行は入れず、ファイルに書いていないものは、決めた値で補う。補ったことは、必ず報告する。

取り込むファイルは3種類: 取引（列の名前は問わない）と、2つのカードネットワークの chargeback ファイル
（それぞれの形式のまま読む）。
"""

import csv
import io
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import UTC

from defusedxml import ElementTree as SafeET

from riskcopilot.inspection.checks import amount, moment
from riskcopilot.inspection.report import FileReport

# The columns of our own transaction file, in its order.
# 私たちの取引ファイルの列。その順番で。
OUR_COLUMNS = (
    "txn_id", "timestamp", "amount", "currency", "payment_method", "txn_type", "txn_kind", "refund_of",
    "card_number", "card_expiry", "card_cvv", "upi_id", "wallet_id", "bank_account", "ifsc", "customer_ref",
    "customer_name", "customer_email", "customer_phone", "merchant_id", "device_fingerprint", "ip_address",
    "beneficiary_account",
)  # fmt: skip
# A field the inspection found -> the column of ours it is written to.
# 確認が見つけた項目 → それを書く、私たちの列。
FROM_FIELD = {
    "txn_id": "txn_id", "currency": "currency", "card": "card_number", "expiry": "card_expiry",
    "cvv": "card_cvv", "customer": "customer_ref", "name": "customer_name", "email": "customer_email",
    "phone": "customer_phone", "merchant": "merchant_id", "device": "device_fingerprint", "ip": "ip_address",
}  # fmt: skip
METHODS = {
    "card": "card", "creditcard": "card", "debitcard": "card", "credit": "card", "debit": "card",
    "upi": "upi", "wallet": "wallet", "ewallet": "wallet", "netbanking": "netbanking",
    "bank": "netbanking", "banktransfer": "netbanking",
}  # fmt: skip
TRANSACTIONS = "transactions_csv"
CHARGEBACKS_A, CHARGEBACKS_B = "chargebacks_network_a", "chargebacks_network_b"
STOPPED, UNREADABLE = "stopped by the inspection", "no ID, time or amount"
FILE_NAMES = {
    TRANSACTIONS: "transactions.csv",
    CHARGEBACKS_A: "chargebacks_network_a.csv",
    CHARGEBACKS_B: "chargebacks_network_b.xml",
}
UNKNOWN_MERCHANT = "M-UNKNOWN"


@dataclass
class Shaped:
    """What of one file is handed to ingestion, and what was done to get there.

    `source` names the ingestion source (None: nothing of this file is taken in, for `why`).
    `ids` are the IDs of the records in `content`, in its order. `assumed` lists what the file
    did not say and was filled in. `left_out` counts the rows not handed on, by reason.

    1つのファイルのうち、取り込みに渡すものと、そこまでにしたこと。

    `source` は、取り込みのソースの名前（None: このファイルからは何も取り込まない。理由は `why`）。
    `ids` は、`content` の中のレコードの ID。その順番で。`assumed` は、ファイルに書いておらず、補ったもの。
    `left_out` は、渡さなかった行の数。理由ごと。
    """

    source: str | None
    content: str = ""
    ids: list[str] = field(default_factory=list)
    assumed: list[str] = field(default_factory=list)
    left_out: dict[str, int] = field(default_factory=dict)
    why: str = ""

    def leave_out(self, reason: str) -> None:
        """Count one row that is not handed on. / 渡さない行を、1つ数える。"""
        self.left_out[reason] = self.left_out.get(reason, 0) + 1

    @property
    def file_name(self) -> str:
        """The name under which ingestion expects this content. / 取り込みが、この中身を探す名前。"""
        return FILE_NAMES[self.source] if self.source else ""


def what_it_is(report: FileReport, header: list[str], text: str) -> str | None:
    """Which of the three kinds a file of records is, from its content. None: none of them.

    Example: a CSV with "dispute_id" and "reason_code" -> the chargeback file of network A; an XML
    whose root is <ChargebackFile> -> network B; a file in which a transaction ID, an amount and a
    time were found -> transactions.

    レコードのファイルが、3種類のどれか。中身から決める。None: どれでもない。
    """
    names = {name.strip().lower() for name in header}
    if report.kind == "csv" and {"dispute_id", "reason_code", "txn_id"} <= names:
        return CHARGEBACKS_A
    if report.kind == "xml" and SafeET.fromstring(text).tag == "ChargebackFile":
        return CHARGEBACKS_B
    if {"txn_id", "amount", "timestamp"} <= set(report.mapping):
        return TRANSACTIONS
    return None


def _stopped(report: FileReport) -> set[int]:
    """The numbers of the rows the inspection stopped. / 確認が止めた行の番号。"""
    return {finding.row for finding in report.findings if finding.level == "stopped" and finding.row}


def _as_csv(columns: tuple[str, ...] | list[str], rows: list[dict[str, str]]) -> str:
    """Rows as CSV text with a header. / 行を、見出しつきの CSV の文字列にする。"""
    out = io.StringIO()
    writer = csv.DictWriter(out, fieldnames=list(columns), extrasaction="ignore", lineterminator="\n")
    writer.writeheader()
    writer.writerows(rows)
    return out.getvalue()


def transactions(
    report: FileReport,
    records: list[tuple[dict[str, str], bool]],
    holder_of: Callable[[str], str],
) -> Shaped:
    """The rows of a transaction file that passed, under our column names.

    In: the inspection's report, the file's records, and a function that turns a card number into
    a reference for its holder (used when the file names no customer; it must not be reversible).
    A column that already carries one of our names is kept as it is; the others come from what
    the inspection understood. Filled in when the file does not say: the currency (INR), the
    payment method (card when the row has a card number, else UPI), the type (payment), the kind
    (purchase), the merchant (M-UNKNOWN) and the customer (from the card, else from the row).

    取引のファイルのうち、通った行を、私たちの列の名前で。

    入力: 確認の報告、ファイルのレコード、カード番号をその持ち主の参照に変える関数
    （ファイルに顧客がないときに使う。元に戻せてはならない）。
    すでに私たちの名前を持つ列は、そのまま残す。それ以外は、確認が理解した対応から写す。
    ファイルに書いていないときに補うもの: 通貨（INR）、支払い手段（行にカード番号があれば card、
    なければ UPI）、種類（payment）、区分（purchase）、加盟店（M-UNKNOWN）、
    顧客（カードから。なければ行から）。
    """
    shaped = Shaped(TRANSACTIONS)
    stopped, mapping = _stopped(report), report.mapping
    assumed: set[str] = set()
    rows = []
    for number, (record, _) in enumerate(records, start=1):
        if number in stopped:
            shaped.leave_out(STOPPED)
            continue

        def given(name: str, record: dict[str, str] = record) -> str:
            """The row's value for a field the inspection found. / 確認が見つけた項目の、行の値。"""
            return record.get(mapping[name], "").strip() if name in mapping else ""

        when, how_much = moment(given("timestamp")), amount(given("amount"))
        if not given("txn_id") or when is None or how_much is None:
            shaped.leave_out(UNREADABLE)
            continue
        row = {name: record[name].strip() for name in OUR_COLUMNS if name in record}
        row |= {ours: given(name) for name, ours in FROM_FIELD.items() if given(name) and not row.get(ours)}
        row["timestamp"] = when.astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ")
        row["amount"] = str(how_much)
        written = (row.get("payment_method") or given("method")).lower()
        method = METHODS.get("".join(filter(str.isalnum, written)))
        if method is None:
            method = "card" if row.get("card_number") else "upi"
            assumed.add(
                "the payment method was not given or not known: card where a card number is, else UPI"
            )
        row["payment_method"] = method
        if row.get("txn_kind") not in ("purchase", "refund"):
            row["txn_kind"] = ""
        for name, value, said in (
            ("currency", "INR", "the currency was not given: INR"),
            ("txn_type", "payment", "the type of transaction was not given: payment"),
            ("txn_kind", "purchase", "purchase or refund was not said: purchase"),
            ("merchant_id", UNKNOWN_MERCHANT, f"the merchant was not given: {UNKNOWN_MERCHANT}"),
        ):
            if not row.get(name):
                row[name] = value
                assumed.add(said)
        if not row.get("customer_ref"):
            card = row.get("card_number", "")
            row["customer_ref"] = holder_of(card) if card else f"UNKNOWN-{row['txn_id']}"
            assumed.add("the customer was not given: one reference per card, or per row without a card")
        rows.append(row)
    shaped.content, shaped.ids = _as_csv(OUR_COLUMNS, rows), [row["txn_id"] for row in rows]
    shaped.assumed = sorted(assumed)
    return shaped


def without(shaped: Shaped, ids: set[str]) -> Shaped:
    """The same transactions without those whose ID is in `ids` (they are stored already).

    同じ取引から、ID が `ids` にあるもの（すでに保存されている）を除いたもの。
    """
    rows = [row for row in csv.DictReader(io.StringIO(shaped.content)) if row["txn_id"] not in ids]
    left = Shaped(shaped.source, _as_csv(OUR_COLUMNS, rows), [row["txn_id"] for row in rows])
    left.assumed, left.left_out, left.why = shaped.assumed, shaped.left_out, shaped.why
    return left


def chargebacks_a(
    report: FileReport, header: list[str], records: list[tuple[dict[str, str], bool]]
) -> Shaped:
    """Network A's chargeback file without the rows the inspection stopped; the rest as it came.

    ネットワーク A の chargeback ファイルから、確認が止めた行を除いたもの。残りは、届いたまま。
    """
    stopped = _stopped(report)
    kept = [record for number, (record, _) in enumerate(records, start=1) if number not in stopped]
    shaped = Shaped(CHARGEBACKS_A, _as_csv(header, kept), [record.get("dispute_id", "") for record in kept])
    if len(kept) < len(records):
        shaped.left_out[STOPPED] = len(records) - len(kept)
    return shaped


def chargebacks_b(report: FileReport, text: str) -> Shaped:
    """Network B's chargeback file without the records the inspection stopped.

    The file says how many records it holds (`count`). When that is not what it holds, the
    difference is reported: records were lost on the way, or added.

    ネットワーク B の chargeback ファイルから、確認が止めたレコードを除いたもの。

    ファイルは、自分が持つレコードの数（`count`）を言っている。実際と違えば、その差を報告する:
    途中でレコードが失われたか、足されたか。
    """
    root, stopped = SafeET.fromstring(text), _stopped(report)
    items = list(root)
    shaped = Shaped(CHARGEBACKS_B)
    said = root.attrib.get("count", "")
    if said.isdigit() and int(said) != len(items):
        shaped.assumed.append(f"the file says it holds {said} records and holds {len(items)}")
    for number, item in enumerate(items, start=1):
        if number in stopped:
            root.remove(item)
            shaped.leave_out(STOPPED)
        else:
            shaped.ids.append((item.findtext("CaseId") or "").strip())
    root.set("count", str(len(shaped.ids)))
    shaped.content = '<?xml version="1.0" encoding="utf-8"?>\n' + SafeET.tostring(root, encoding="unicode")
    return shaped
