"""What stops a row, and what is protected instead. Every value of every column is looked at.

行を止めるものと、止めずに保護するもの。すべての列の、すべての値を見る。
"""

import re
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from decimal import Decimal, InvalidOperation

from riskcopilot.llm.untrusted import instruction_like
from riskcopilot.protection.text import card_number_spans

# Why a row is stopped. The sentence is what a person reads in the report.
# 行を止める理由。文は、報告の中で人が読むもの。
STOPPED = {
    "CVV": "A card verification value written into a text: it must never be stored",
    "PIN": "PIN or magnetic stripe data: it must never be stored",
    "SECRET": "A secret (a key, a token or a password)",
    "FORMULA": "A formula a spreadsheet would run",
    "SCRIPT": "Script or markup a browser would run",
    "SQL": "A fragment of a database command",
    "INSTRUCTION": "Text written to steer a language model",
    "PATH": "A path that leaves its folder or names a system file",
    "HIDDEN": "Control characters or hidden direction marks in a value",
    "TOO_LONG": "A value longer than 4,000 characters",
    "BROKEN": "The record cannot be read",
    "COLUMNS": "Not as many values as the header has columns",
    "MISSING": "A value every transaction needs is missing",
    "AMOUNT": "The amount is not a positive number",
    "TIME": "The date and time cannot be read",
    "FUTURE": "The date lies in the future",
    "CURRENCY": "The currency is not a three-letter code",
    "DUPLICATE": "The same transaction ID appeared earlier in the file",
}
# What is found and does not stop a row: it is replaced by a token when the row is admitted.
# 見つかっても行を止めないもの: 行を受け入れるときに、トークンに置き換える。
PROTECTED = {
    "CVV_REMOVED": "Card verification values: removed on admission and never stored (a security event each)",
    "EXPIRY_REMOVED": "Card expiry dates: removed on admission and never stored",
    "CARD_NUMBER": "Card numbers in clear (a token replaces each on admission; the last four digits stay)",
    "CARD_NUMBER_ELSEWHERE": "Card numbers in a column or a text that is not meant for them (same treatment)",
    "EMAIL": "E-mail addresses (a token replaces each on admission)",
    "PHONE": "Phone numbers (a token replaces each on admission)",
}
MAX_LENGTH = 4000

_CVV_IN_TEXT = re.compile(r"\b(?:cvv2?|cvc2?|security\s+code|card\s+code)\b\W{0,4}\d{3,4}\b", re.IGNORECASE)
_NUMBER = re.compile(r"^[+-]?[\d,]*\.?\d+(?:[eE][+-]?\d+)?$")
_PHONE = re.compile(r"^\+?[\d\s().-]{7,20}$")
_EMAIL = re.compile(r"\b[\w.+-]+@[\w-]+(?:\.[\w-]+)+\b")
_SCRIPT = re.compile(
    r"<\s*/?\s*(?:script|iframe|object|embed|svg|img)\b|javascript\s*:|\bon(?:error|load|click|mouseover|focus)\s*=",
    re.IGNORECASE,
)
_SQL = re.compile(
    r"'\s*(?:or|and)\s+['\"]?\w+['\"]?\s*=\s*['\"]?\w+"
    r"|;\s*(?:drop|delete|truncate|alter|update|insert)\s"
    r"|\bunion\s+(?:all\s+)?select\b|\bxp_cmdshell\b|'\s*--|\b(?:pg_)?sleep\s*\(\s*\d+\s*\)",
    re.IGNORECASE,
)
_PATH = re.compile(
    r"\.\.[\\/]|/etc/(?:passwd|shadow)\b|\bfile://|[A-Za-z]:\\(?:Windows|Users)\\", re.IGNORECASE
)
_HIDDEN = re.compile("[\x00-\x08\x0b\x0c\x0e-\x1f\x7f​‪-‮⁦-⁩]")
_SECRET = re.compile(
    r"\bsk-[A-Za-z0-9_-]{20,}|\bAKIA[0-9A-Z]{16}\b|-----BEGIN [A-Z ]*PRIVATE KEY-----"
    r"|\beyJ[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}\.|\bgh[pousr]_[A-Za-z0-9]{30,}"
    r"|\b(?:password|passwd|pwd|secret|api[_-]?key|token)\s*[:=]\s*\S{6,}",
    re.IGNORECASE,
)
_TIME_FORMATS = (
    "%Y-%m-%d %H:%M:%S", "%Y-%m-%d %H:%M", "%Y-%m-%d", "%d-%m-%Y %H:%M:%S", "%d-%m-%Y %H:%M", "%d-%m-%Y",
    "%d/%m/%Y %H:%M:%S", "%d/%m/%Y %H:%M", "%d/%m/%Y", "%m/%d/%Y %H:%M:%S", "%m/%d/%Y %H:%M", "%m/%d/%Y",
    "%Y/%m/%d %H:%M:%S", "%Y/%m/%d", "%d %b %Y %H:%M:%S", "%d %b %Y", "%Y%m%d%H%M%S", "%Y%m%d",
)  # fmt: skip
# Columns whose numbers are never card numbers, however long they are.
# どれだけ長くても、カード番号ではない数字が入る列。
_NOT_CARDS = ("txn_id", "timestamp", "amount", "phone", "customer", "merchant", "device", "ip")


@dataclass(frozen=True)
class Finding:
    """One thing found. `level`: "refused" (the file), "stopped" (a row), "protected" or "suspected".

    It names where (row and column), never what: the value itself is not kept.

    見つけたもの1件。`level`: "refused"（ファイル）、"stopped"（行）、"protected"、"suspected"。
    どこにあるか（行と列）を持つ。何があったか（値そのもの）は持たない。
    """

    code: str
    level: str
    row: int | None = None
    column: str | None = None


def card_numbers(value: str) -> int:
    """How many card numbers a value holds: 13 to 19 digits that pass the Luhn check.

    Found as free-text protection finds them, however the number is written (spaces, hyphens, dots,
    groups, digits of another script). Example: a value holding one valid 16-digit number -> 1;
    an order number of 16 digits that fails the check -> 0.

    値の中にあるカード番号の数: Luhn の検査に通る 13〜19 桁。自由記述の保護と同じ見つけ方で、
    書き方（空白、ハイフン、点、組、ほかの文字体系の数字）を問わない。
    """
    found = 0
    for start, end in card_number_spans(value):
        first = next(character for character in value[start:end] if character.isdigit())
        if str(int(first)) in "23456":
            found += 1
    return found


def moment(value: str) -> datetime | None:
    """A date and time as written by a stranger, or None when it cannot be read.

    Read: ISO 8601, the day-first and month-first forms with "-" or "/", and seconds or
    milliseconds since 1970. A time without a zone is taken as UTC.
    Example: "2026-12-01T10:15:00Z", "01/12/2026 10:15" and "1796120100" are all read.

    知らない人が書いた日時。読めなければ None。

    読めるもの: ISO 8601、"-" や "/" を使った日が先・月が先の形、1970 年からの秒またはミリ秒。
    タイムゾーンのない時刻は、UTC として扱う。
    """
    text = value.strip()
    if not text:
        return None
    if text.isdigit() and len(text) in (10, 13):
        return datetime.fromtimestamp(int(text) / (1000 if len(text) == 13 else 1), UTC)
    try:
        read = datetime.fromisoformat(text.replace("Z", "+00:00"))
    except ValueError:
        read = None
        for shape in _TIME_FORMATS:
            try:
                read = datetime.strptime(text, shape)  # noqa: DTZ007 - the zone is set just below
            except ValueError:
                continue
            break
    if read is None:
        return None
    return read if read.tzinfo else read.replace(tzinfo=UTC)


def amount(value: str) -> Decimal | None:
    """An amount as written by a stranger, or None when it is not a finite number.

    Currency signs, spaces and thousands separators are taken out first.
    Example: "1,250.00" -> Decimal("1250.00"); "₹ 499" -> Decimal("499"); "N/A" -> None.

    知らない人が書いた金額。有限の数でなければ None。通貨の記号、空白、桁区切りは、先に取り除く。
    """
    text = re.sub(r"[^\d.eE+-]", "", value.replace(",", ""))
    try:
        number = Decimal(text)
    except InvalidOperation:
        return None
    return number if number.is_finite() else None


def is_formula(value: str) -> bool:
    """Whether a spreadsheet would run a value as a formula when the file is opened in one.

    A value that starts with "=", or with "+", "-" or "@" and is neither a number nor a phone
    number. Example: "=HYPERLINK(...)" -> True; "-12.50" -> False; "+91 98765 43210" -> False.

    ファイルを表計算ソフトで開いたとき、その値が式として実行されるかどうか。
    "=" で始まる値。または "+"・"-"・"@" で始まり、数でも電話番号でもない値。
    """
    text = value.lstrip(" \t\r\n")
    if not text or text[0] not in "=+-@":
        return False
    if text[0] == "=":
        return True
    if text[0] == "@":
        return "(" in text
    return not (_NUMBER.match(text) or _PHONE.match(text))


def check_value(value: str, field: str | None = None) -> tuple[list[str], list[str]]:
    """Look at one value. Out: the codes that stop its row, and the codes of what is protected.

    `field` is what the value's column means (a key of `columns.FIELDS`), or None for a column
    nobody recognised and for free text.

    値を1つ見る。出力: その行を止めるコードと、保護するもののコード。
    `field` は、その値の列の意味（`columns.FIELDS` のキー）。誰にも分からなかった列と、自由な文章では None。
    """
    stopped, protected = [], []
    if not value:
        return stopped, protected
    if len(value) > MAX_LENGTH:
        stopped.append("TOO_LONG")
    # In a column of its own a verification value can be taken out whole, as ordinary ingestion does
    # (POL-007). Inside a text it cannot be cut out with certainty, so the row stays out.
    # 専用の列にあるセキュリティコードは、ふつうの取り込みと同じく、丸ごと取り除ける（POL-007）。
    # 文章の中にあるものは、確実には切り取れないので、行ごと入れない。
    if field == "cvv" and value.strip():
        protected.append("CVV_REMOVED")
    elif _CVV_IN_TEXT.search(value):
        stopped.append("CVV")
    if field == "expiry" and value.strip():
        protected.append("EXPIRY_REMOVED")
    if field == "pin":
        stopped.append("PIN")
    for code, pattern in (
        ("SECRET", _SECRET),
        ("SCRIPT", _SCRIPT),
        ("SQL", _SQL),
        ("PATH", _PATH),
        ("HIDDEN", _HIDDEN),
    ):
        if pattern.search(value):
            stopped.append(code)
    if is_formula(value):
        stopped.append("FORMULA")
    if len(value) >= 20 and instruction_like(value):
        stopped.append("INSTRUCTION")
    if field == "card":
        digits = re.sub(r"[ -]", "", value)
        if digits.isdigit() and 13 <= len(digits) <= 19:
            protected.append("CARD_NUMBER")
    elif field not in _NOT_CARDS and card_numbers(value):
        protected.append("CARD_NUMBER_ELSEWHERE")
    if field == "email" or (field is None and _EMAIL.search(value)):
        protected.append("EMAIL")
    if field == "phone":
        protected.append("PHONE")
    return stopped, protected


def check_row(
    number: int, row: dict[str, str], mapping: dict[str, str], seen: set[str], now: datetime
) -> list[Finding]:
    """Everything found in one row. `seen` collects the transaction IDs of the rows before it.

    In: the row's number (from 1), its values by column, the field -> column mapping of the file,
    and the moment to compare dates with.

    1行の中で見つけたものすべて。`seen` には、それより前の行の取引 ID がたまる。
    入力: 行の番号（1から）、列ごとの値、ファイルの「項目 → 列」の対応、日付を比べる基準の時刻。
    """
    found: list[Finding] = []
    meaning = {column: field for field, column in mapping.items()}
    for column, value in row.items():
        stopped, protected = check_value(value, meaning.get(column))
        found += [Finding(code, "stopped", number, column) for code in stopped]
        found += [Finding(code, "protected", number, column) for code in protected]

    def stop(code: str, field: str) -> None:
        """Note that the row is stopped for what one of our fields holds.

        項目の中身を理由に、行を止めると記録する。
        """
        found.append(Finding(code, "stopped", number, mapping[field]))

    for field in ("txn_id", "amount", "timestamp"):
        if field in mapping and not row.get(mapping[field], "").strip():
            stop("MISSING", field)
    if "amount" in mapping and row.get(mapping["amount"], "").strip():
        number_read = amount(row[mapping["amount"]])
        if number_read is None or number_read <= 0:
            stop("AMOUNT", "amount")
    if "timestamp" in mapping and row.get(mapping["timestamp"], "").strip():
        at = moment(row[mapping["timestamp"]])
        if at is None:
            stop("TIME", "timestamp")
        elif at > now + timedelta(days=1):
            stop("FUTURE", "timestamp")
    if "currency" in mapping and not re.fullmatch(r"\s*[A-Za-z]{3}\s*", row.get(mapping["currency"], "")):
        stop("CURRENCY", "currency")
    if "txn_id" in mapping and (identity := row.get(mapping["txn_id"], "").strip()):
        if identity in seen:
            stop("DUPLICATE", "txn_id")
        seen.add(identity)
    return found


def check_text(text: str) -> list[Finding]:
    """Everything found in a free text (a document, an e-mail). Same checks as for a value nobody recognised.

    Not looked for: a formula (a document is not opened in a spreadsheet) and the length.

    自由な文章（文書、メール）の中で見つけたものすべて。誰にも分からなかった列の値と、同じ確認をする。
    """
    stopped, protected = check_value(text[: MAX_LENGTH * 50])
    stopped = [code for code in stopped if code not in ("TOO_LONG", "FORMULA")]
    return [Finding(code, "stopped") for code in dict.fromkeys(stopped)] + [
        Finding(code, "protected") for code in dict.fromkeys(protected)
    ]
