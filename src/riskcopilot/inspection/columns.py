"""Which column of a stranger's file means what. Their names are not ours.

知らない人のファイルの、どの列が何を意味するか。列の名前は、私たちのものとは違う。
"""

import re

# What we look for, and the names it goes by. A name is compared after it was made lower case and
# everything that is not a letter or a digit was taken out: "Card Number", "card_number" and
# "cardNumber" are the same name.
# 探すものと、その呼ばれ方。名前は、小文字にし、文字と数字以外を取り除いてから比べる:
# "Card Number"・"card_number"・"cardNumber" は、同じ名前。
FIELDS: dict[str, tuple[str, ...]] = {
    "txn_id": ("txnid", "transactionid", "transid", "eventid", "paymentid", "orderid", "reference", "id"),
    "timestamp": (
        "timestamp",
        "occurredat",
        "datetime",
        "transactiondate",
        "transactiontime",
        "txntime",
        "txndate",
        "createdat",
        "date",
        "time",
    ),  # fmt: skip
    "amount": ("amount", "amt", "amountvalue", "transactionamount", "txnamount", "value", "total"),
    "currency": ("currency", "amountcurrency", "curr", "ccy"),
    "card": (
        "cardnumber",
        "paymentcardnumber",
        "card",
        "pan",
        "ccnumber",
        "creditcard",
        "creditcardnumber",
        "cardno",
        "primaryaccountnumber",
    ),  # fmt: skip
    "cvv": ("cvv", "cvc", "cvv2", "cvc2", "cid", "securitycode", "cardverificationvalue", "cardcode"),
    "pin": ("pin", "pinblock", "cardpin", "track1", "track2", "trackdata", "magstripe"),
    "expiry": ("expiry", "expirydate", "exp", "expdate", "cardexpiry", "validthru"),
    "customer": (
        "customerref",
        "customerid",
        "customer",
        "userid",
        "accountid",
        "payer",
        "payerid",
        "sender",
        "nameorig",
        "cardholderid",
    ),  # fmt: skip
    "merchant": ("merchantid", "merchant", "payee", "payeeid", "mid", "namedest", "storeid"),
    "device": ("deviceid", "device", "devicefingerprint", "fingerprint"),
    "ip": ("ip", "ipaddress", "clientip", "sourceip", "remoteaddr"),
    "status": ("status", "result", "outcome", "responsecode", "authresult", "decision"),
    "email": ("email", "customeremail", "emailaddress", "mail"),
    "phone": ("phone", "customerphone", "mobile", "phonenumber", "msisdn"),
    "name": ("customername", "cardholdername", "cardholder", "name", "fullname"),
    "method": ("paymentmethod", "method", "channel", "paymenttype", "instrument"),
}
# Fields without which a row cannot be looked at as a transaction.
# これがないと、行を取引として見られない項目。
NEEDED = ("txn_id", "amount", "timestamp")
_PLAIN = re.compile(r"[^a-z0-9]")
_WORD = re.compile(r"[A-Z]+(?![a-z])|[A-Z]?[a-z]+|\d+")


def plain(name: str) -> str:
    """A column name without case and punctuation. Example: "Card Number" -> "cardnumber".

    大文字小文字と記号を取り除いた列の名前。例: "Card Number" → "cardnumber"。
    """
    return _PLAIN.sub("", name.lower())


def endings(name: str) -> list[str]:
    """The ends of a column name, cut at its word boundaries, longest first.

    Example: "payment.card.number" -> ["paymentcardnumber", "cardnumber", "number"];
    "cardCvv" -> ["cardcvv", "cvv"]. A name is only ever cut between words, so "company" never
    becomes "pan".

    列の名前の末尾を、単語の切れ目で切ったもの。長い順。
    名前を切るのは単語のあいだだけなので、"company" が "pan" になることはない。
    """
    words = [word.lower() for word in _WORD.findall(name)]
    return ["".join(words[start:]) for start in range(len(words))]


def match(columns: list[str]) -> tuple[dict[str, str], list[str]]:
    """Find our fields among a file's columns. Out: field -> column, and the columns nobody claimed.

    A column whose whole name is one of ours wins over a column that only ends with one
    ("payment.card.number" ends with "card number"); the first column that fits a field keeps it.
    Example: ["TransactionID", "Amt", "Card Number", "notes"] ->
    ({"txn_id": "TransactionID", "amount": "Amt", "card": "Card Number"}, ["notes"]).

    ファイルの列の中から、私たちの項目を探す。出力: 項目 → 列、と、どの項目にもならなかった列。

    名前の全体が一致する列が、末尾だけが一致する列（"payment.card.number" は "card number" で終わる）より
    優先される。ある項目に合う最初の列が、その項目になる。
    """
    found: dict[str, str] = {}
    taken: set[str] = set()
    for whole in (True, False):
        for field, names in FIELDS.items():
            if field in found:
                continue
            for column in columns:
                fits = plain(column) in names if whole else any(end in names for end in endings(column)[1:])
                if column not in taken and fits:
                    found[field] = column
                    taken.add(column)
                    break
    return found, [column for column in columns if column not in taken]
