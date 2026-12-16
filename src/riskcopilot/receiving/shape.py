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
import json
import re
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
DEVICE_LOGS, COMPLAINTS, COMPLAINTS_EML, POLICIES = (
    "device_gateway_logs", "complaints_text", "complaints_eml", "policies",
)  # fmt: skip
# The fields that say what a file of JSON records is. / JSON のレコードのファイルが何かを示す項目。
LOG_FIELDS = {"event_id", "ts", "source", "event"}
COMPLAINT_FIELDS = {"complaint_id", "received_at", "body"}
STOPPED, UNREADABLE = "stopped by the inspection", "no ID, time or amount"
FILE_NAMES = {
    TRANSACTIONS: "transactions.csv",
    CHARGEBACKS_A: "chargebacks_network_a.csv",
    CHARGEBACKS_B: "chargebacks_network_b.xml",
    DEVICE_LOGS: "device_gateway_logs.jsonl",
    COMPLAINTS: "complaints/complaints_text.jsonl",
    POLICIES: "policies/register.csv",
}
POLICY_ID = re.compile(r"^(POL-\d{3,})", re.IGNORECASE)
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
    # Further files, by their path under the folder ingestion reads (an e-mail, a policy's PDF).
    # ほかのファイル。取り込みが読むフォルダーの中のパスで（メール、ポリシーの PDF）。
    extra: dict[str, bytes] = field(default_factory=dict)

    def leave_out(self, reason: str) -> None:
        """Count one row that is not handed on. / 渡さない行を、1つ数える。"""
        self.left_out[reason] = self.left_out.get(reason, 0) + 1

    @property
    def file_name(self) -> str:
        """The name under which ingestion expects this content. / 取り込みが、この中身を探す名前。"""
        return FILE_NAMES.get(self.source or "", "")

    def files(self) -> dict[str, bytes]:
        """Every file to write for ingestion, by its path. Example: {"transactions.csv": b"txn_id,..."}.

        取り込みのために書くファイルすべて。パスごとに。
        """
        main = {self.file_name: self.content.encode("utf-8")} if self.content else {}
        return main | self.extra


def what_it_is(report: FileReport, header: list[str], text: str) -> str | None:
    """Which of the three kinds a file of records is, from its content. None: none of them.

    Example: a CSV with "dispute_id" and "reason_code" -> the chargeback file of network A; an XML
    whose root is <ChargebackFile> -> network B; a file in which a transaction ID, an amount and a
    time were found -> transactions.

    レコードのファイルが、3種類のどれか。中身から決める。None: どれでもない。
    """
    names = {name.strip().lower() for name in header}
    # Example: a JSON Lines file with "event_id", "ts", "source" and "event" -> device and gateway
    # logs; with "complaint_id", "received_at" and "body" -> complaints.
    # 例: "event_id"・"ts"・"source"・"event" を持つ JSON Lines → 端末とゲートウェイのログ。
    # "complaint_id"・"received_at"・"body" を持つもの → 苦情。
    if report.kind == "csv" and {"dispute_id", "reason_code", "txn_id"} <= names:
        return CHARGEBACKS_A
    if report.kind == "xml" and SafeET.fromstring(text).tag == "ChargebackFile":
        return CHARGEBACKS_B
    if report.kind in ("json", "jsonl") and LOG_FIELDS <= names:
        return DEVICE_LOGS
    if report.kind in ("json", "jsonl") and COMPLAINT_FIELDS <= names:
        return COMPLAINTS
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


def _objects(kind: str, text: str) -> list[object]:
    """The JSON values of a file in the order the inspection numbered them, with their own types.

    The inspection turns every value into text to look at it; ingestion wants the numbers back.

    ファイルの JSON の値を、確認が番号を付けた順に、元の型のまま。
    確認は、見るためにすべての値を文字列にする。取り込みには、数は数のまま渡したい。
    """
    if kind == "json":
        data = json.loads(text)
        if isinstance(data, dict):
            lists = [value for value in data.values() if isinstance(value, list) and value]
            data = lists[0] if lists else [data]
        return list(data)
    found: list[object] = []
    for line in (line for line in text.splitlines() if line.strip()):
        try:
            found.append(json.loads(line))
        except ValueError:
            found.append(None)
    return found


def json_records(source: str, report: FileReport, text: str, id_field: str) -> Shaped:
    """The records of a JSON or JSON Lines file that passed, as JSON Lines, for `source`.

    A record the inspection stopped, or one that is not a whole JSON object, is left out.
    Example: device logs with 3 records, the second stopped -> 2 lines, IDs of the first and third.

    JSON か JSON Lines のファイルのうち、通ったレコードを、`source` 向けの JSON Lines にする。
    確認が止めたレコードと、JSON のオブジェクトとして欠けているものは、渡さない。
    """
    shaped, stopped, lines = Shaped(source), _stopped(report), []
    for number, item in enumerate(_objects(report.kind, text), start=1):
        if number in stopped or not isinstance(item, dict):
            shaped.leave_out(STOPPED)
            continue
        lines.append(json.dumps(item, ensure_ascii=False))
        shaped.ids.append(str(item.get(id_field, "")))
    shaped.content = "\n".join(lines) + "\n" if lines else ""
    return shaped


def complaint_email(raw: bytes, digest: str) -> Shaped:
    """One e-mail as a complaint, named by its content so that the same mail is one complaint.

    The reader takes the complaint's ID from the file's name and its time from the mail's date.

    メール1通を苦情にする。名前は中身から付け、同じメールは1件の苦情になるようにする。
    読み手は、苦情の ID をファイル名から、時刻をメールの日付から取る。
    """
    complaint_id = f"EML-{digest[:12].upper()}"
    return Shaped(COMPLAINTS_EML, ids=[complaint_id], extra={f"complaints/eml/{complaint_id}.eml": raw})


def complaint_text(text: str, digest: str, received_at: str) -> Shaped:
    """A plain text as one complaint received now, named by its content.

    The first line, if short, is the subject. Example: "Card charged twice\nI was charged ..." ->
    subject "Card charged twice".

    ただの文章を、いま受け取った苦情1件にする。名前は中身から付ける。最初の行が短ければ、それが件名。
    """
    complaint_id = f"TXT-{digest[:12].upper()}"
    first = text.strip().splitlines()[0].strip() if text.strip() else ""
    record = {
        "complaint_id": complaint_id, "channel": "text", "received_at": received_at,
        "subject": first if 0 < len(first) <= 120 else "", "body": text.strip(),
    }  # fmt: skip
    shaped = Shaped(
        COMPLAINTS, ids=[complaint_id], assumed=["the time received is the time it was handed over"]
    )
    shaped.content = json.dumps(record, ensure_ascii=False) + "\n"
    return shaped


def policy(name: str, raw: bytes, digest: str) -> Shaped:
    """A PDF as one of our risk policies: its ID from the name if it starts with one, its title from the name.

    Example: "POL-009 Refund limits.pdf" -> ID "POL-009", title "Refund limits"; "rules.pdf" ->
    ID "POL-" and the first eight characters of the content's hash, title "rules".

    PDF を、自社のリスクポリシー1本にする。ID は、名前がそれで始まれば名前から。題は名前から。
    """
    stem = re.sub(r"\.pdf$", "", name.rsplit("/", 1)[-1], flags=re.IGNORECASE)
    stem = stem.split("__", 1)[-1]
    found = POLICY_ID.match(stem)
    policy_id = found.group(1).upper() if found else f"POL-{digest[:8].upper()}"
    title = re.sub(r"[_\s-]+", " ", stem[found.end() :] if found else stem).strip() or policy_id
    register = io.StringIO()
    writer = csv.writer(register, lineterminator="\n")
    writer.writerow(["policy_id", "title", "file_name"])
    writer.writerow([policy_id, title, f"{policy_id}.pdf"])
    shaped = Shaped(POLICIES, ids=[policy_id], extra={f"policies/{policy_id}.pdf": raw})
    shaped.content = register.getvalue()
    if not found:
        shaped.assumed.append("the name does not start with a policy ID; one was made from the content")
    return shaped
