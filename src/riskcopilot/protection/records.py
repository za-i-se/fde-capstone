"""Protect one record of a structured source, field by field, by a declared rule.

Every source has a table that says what happens to each of its fields:

    keep         the field is not sensitive and analysis needs it (IDs, amounts, times)
    drop         the field is removed and never stored (CVV, card expiry)
    token(kind)  the value is replaced by its token; harmless clear parts are added beside it
    instrument   a field that holds a card, a UPI ID, a wallet or an account, depending on another field
    beneficiary  "account/IFSC" or a UPI ID
    text         free text; it is handed to the text protector (text.py)
    known        values that are only used to find themselves in the record's text; not stored

A field without a rule is an error. A column that someone adds to a source later can therefore
not reach the database unprotected: the pipeline stops until a rule is written for it.

Nested records are addressed with dotted names ("payment.card.number"), and the result is flat.
Beside a tokenised field `x`, its companions are written as `x_bin`, `x_last4`, `x_bank`,
`x_subnet`, `x_family`, `x_stem` and `x_block` (see tokens.py).

決まった形のソースのレコード1件を、宣言した規則に従って、項目ごとに保護する。

ソースごとに、各項目をどうするかを書いた表を持つ（上の一覧）:
keep（機密でなく、分析に要る）、drop（取り除き、保存しない）、token（トークンに置き換え、
害のない平文の部分を横に足す）、instrument（別の項目しだいで、カード・UPI・ウォレット・口座の
どれかが入る項目）、beneficiary（「口座/IFSC」か UPI ID）、text（自由な文章。text.py の部品に渡す）、
known（そのレコードの文章の中で同じ値を探すためだけに使う値。保存しない）。

規則のない項目はエラーにする。あとから誰かがソースに列を足しても、保護されないまま
データベースに届くことはない。その項目の規則を書くまで、処理は止まる。

入れ子のレコードは、点でつないだ名前（"payment.card.number"）で指し、結果は平らな辞書になる。
トークンにした項目 `x` の横には、付属の値が `x_bin`、`x_last4`、`x_bank`、`x_subnet`、`x_family`、
`x_stem`、`x_block` として入る（tokens.py を参照）。
"""

from collections.abc import Callable
from dataclasses import dataclass, field

from riskcopilot.protection.text import TextResult
from riskcopilot.protection.tokens import VAULTED, Kind, Tokenizer
from riskcopilot.protection.vault import Vault

# What protects a text: (text, the sensitive values already found in the same record) -> result.
# 文章を保護するもの:（文章、同じレコードで既に見つかっている機密の値）→ 結果。
ProtectText = Callable[..., TextResult]
METHOD_KIND = {"card": Kind.PAN, "upi": Kind.UPI, "wallet": Kind.WALLET, "netbanking": Kind.ACCOUNT}


@dataclass(frozen=True)
class Rule:
    """What to do with one field. Use the constructors below instead of building it by hand.

    1つの項目をどうするか。手で組み立てず、下の関数と定数を使う。
    """

    action: str
    kind: Kind | None = None
    method_field: str | None = None
    event: str | None = None
    strict: bool = False


KEEP = Rule("keep")
TEXT = Rule("text")
# Text read by OCR: its characters cannot be trusted, so leftovers of identifiers are removed too.
# OCR で読んだ文章。文字を信用できないので、識別子の残りも取り除く。
TEXT_FROM_OCR = Rule("text", strict=True)
BENEFICIARY = Rule("beneficiary")
DROP = Rule("drop")
# A CVV must never have reached us. Removing one is counted as a security event (POL-007).
# CVV は、そもそも届いてはいけない値。取り除いたら、セキュリティイベントとして数える（POL-007）。
DROP_CVV = Rule("drop", event="cvv_removed")


def token(kind: Kind) -> Rule:
    """A rule that replaces the field by a token of the given kind.

    その項目を、指定した種類のトークンに置き換える規則。
    """
    return Rule("token", kind=kind)


def known(kind: Kind) -> Rule:
    """A rule for a field that lists values to look for in the record's text; the field is not stored.

    Example: the names found in the other documents of the same dispute's evidence pack.

    そのレコードの文章の中で探す値を並べた項目の規則。項目そのものは保存しない。

    例: 同じ異議の証拠の、ほかの文書で見つかった氏名。
    """
    return Rule("known", kind=kind)


def instrument(method_field: str) -> Rule:
    """A rule for a field whose kind depends on the payment method named in `method_field`.

    Example: with payment_method "card" the field is a card number, with "upi" a UPI ID.

    `method_field` の項目にある決済手段しだいで種類が変わる項目の規則。

    例: payment_method が "card" ならカード番号、"upi" なら UPI ID として扱う。
    """
    return Rule("instrument", method_field=method_field)


# One table per source. The names are the fields as they arrive (dotted for nested records;
# "Element@attribute" for the attributes of network B's XML).
# ソースごとに表を1つ。名前は、届いたままの項目名（入れ子は点でつなぐ。
# ネットワーク B の XML の属性は "要素@属性"）。
RULES: dict[str, dict[str, Rule]] = {
    "transactions_csv": {
        "txn_id": KEEP,
        "timestamp": KEEP,
        "amount": KEEP,
        "currency": KEEP,
        "payment_method": KEEP,
        "txn_type": KEEP,
        "txn_kind": KEEP,
        "refund_of": KEEP,
        "card_number": token(Kind.PAN),
        "card_expiry": DROP,
        "card_cvv": DROP_CVV,
        "upi_id": token(Kind.UPI),
        "wallet_id": token(Kind.WALLET),
        "bank_account": token(Kind.ACCOUNT),
        "ifsc": token(Kind.IFSC),
        "customer_ref": KEEP,
        "customer_name": token(Kind.NAME),
        "customer_email": token(Kind.EMAIL),
        "customer_phone": token(Kind.PHONE),
        "merchant_id": KEEP,
        "device_fingerprint": token(Kind.DEVICE),
        "ip_address": token(Kind.IP),
        "beneficiary_account": BENEFICIARY,
    },
    "transactions_stream": {
        "event_id": KEEP,
        "occurred_at": KEEP,
        "amount.value": KEEP,
        "amount.currency": KEEP,
        "type": KEEP,
        "kind": KEEP,
        "refund_of": KEEP,
        "payment.method": KEEP,
        "payment.card.number": token(Kind.PAN),
        "payment.card.expiry": DROP,
        "payment.card.cvv": DROP_CVV,
        "payment.upi_id": token(Kind.UPI),
        "payment.wallet_id": token(Kind.WALLET),
        "payment.bank.account": token(Kind.ACCOUNT),
        "payment.bank.ifsc": token(Kind.IFSC),
        "payment.beneficiary": BENEFICIARY,
        "customer.ref": KEEP,
        "customer.name": token(Kind.NAME),
        "customer.email": token(Kind.EMAIL),
        "customer.phone": token(Kind.PHONE),
        "merchant_id": KEEP,
        "device.fingerprint": token(Kind.DEVICE),
        "device.ip": token(Kind.IP),
    },
    "chargebacks_network_a": {
        "dispute_id": KEEP,
        "txn_id": KEEP,
        "reason_code": KEEP,
        "reason_description": TEXT,
        "dispute_amount": KEEP,
        "currency": KEEP,
        "payment_method": KEEP,
        "account_number": instrument("payment_method"),
        "account_holder_name": token(Kind.NAME),
        "merchant_id": KEEP,
        "received_at": KEEP,
        "due_at": KEEP,
        "status": KEEP,
        "responded_at": KEEP,
    },
    "chargebacks_network_b": {
        "CaseId": KEEP,
        "AcquirerReference": KEEP,
        "Reason": TEXT,
        "Reason@code": KEEP,
        "Amount@currency": KEEP,
        "Amount@minorUnits": KEEP,
        "Instrument": instrument("Instrument@type"),
        "Instrument@type": KEEP,
        "AccountHolder": token(Kind.NAME),
        "MerchantId": KEEP,
        "Received": KEEP,
        "RespondBy": KEEP,
        "State": KEEP,
        "RespondedAt": KEEP,
    },
    "device_gateway_logs": {
        "event_id": KEEP,
        "ts": KEEP,
        "source": KEEP,
        "event": KEEP,
        "level": KEEP,
        "customer_ref": KEEP,
        "txn_ref": KEEP,
        "txn_id": KEEP,
        "merchant_id": KEEP,
        "method": KEEP,
        "response_code": KEEP,
        "latency_ms": KEEP,
        "host": KEEP,
        "program": KEEP,
        "device.fingerprint": token(Kind.DEVICE),
        "device.os": KEEP,
        "device.app_version": KEEP,
        "network.ip": token(Kind.IP),
        "client.device_fingerprint": token(Kind.DEVICE),
        "client.ip": token(Kind.IP),
        # Already cut down by the gateway to the parts that may be kept.
        # ゲートウェイの側で、残してよい部分だけに切り詰めてある。
        "card.bin": KEEP,
        "card.last4": KEEP,
        "username": token(Kind.EMAIL),
        "message": TEXT,
    },
    "complaints_text": {
        "complaint_id": KEEP,
        "received_at": KEEP,
        "channel": KEEP,
        "customer.name": token(Kind.NAME),
        "customer.email": token(Kind.EMAIL),
        "customer.phone": token(Kind.PHONE),
        "subject": TEXT,
        "body": TEXT,
    },
    "evidence": {
        "evidence_id": KEEP,
        "dispute_id": KEEP,
        "merchant_id": KEEP,
        "uploaded_at": KEEP,
        "file_name": KEEP,
        "declared_type": KEEP,
        "format": KEEP,
        "extraction": KEEP,
        "body": TEXT,
        "body_from_ocr": TEXT_FROM_OCR,
        "names_in_pack": known(Kind.NAME),
    },
    # Policies are written by the company itself and hold no customer data. Their text still goes
    # through the rules (a secret or a card number pasted into a policy would be removed).
    # ポリシーは会社自身が書いたもので、顧客のデータを含まない。それでも文章は規則に通す
    # （ポリシーにシークレットやカード番号が貼り付けられていたら、取り除く）。
    "policies": {
        "policy_id": KEEP,
        "title": KEEP,
        "version": KEEP,
        "effective_from": KEEP,
        "owner": KEEP,
        "file_name": KEEP,
        "body": TEXT,
    },
    "reason_codes": {
        "network": KEEP,
        "reason_code": KEEP,
        "category": KEEP,
        "description": KEEP,
        "response_days": KEEP,
        "required_evidence": KEEP,
    },
    "merchants": {
        "merchant_id": KEEP,
        "legal_name": KEEP,
        "category": KEEP,
        "city": KEEP,
        "onboarded_on": KEEP,
        "settlement_account": token(Kind.ACCOUNT),
        "settlement_ifsc": token(Kind.IFSC),
    },
}


def sensitive_values(source: str, record: dict) -> list[str]:
    """The clear values of a record that must not be seen outside: everything its rules do not keep.

    For a name, each of its words is listed too, so that a first name alone is also hidden.
    Used to blank these values in log lines while the record is being handled (log_safety.hiding).

    レコードの平文の値のうち、外に見せてはいけないもの: 規則が「そのまま残す」としていない値すべて。

    氏名は、その1語ずつも挙げる。名だけが出た場合にも伏せられるようにするため。
    レコードを処理しているあいだ、これらの値をログの行で伏せるのに使う（log_safety.hiding）。
    """
    rules = RULES[source]
    values = []
    for name, value in flatten(record).items():
        rule = rules.get(name)
        if value in (None, "") or (rule is not None and rule.action == "keep"):
            continue
        for item in value if isinstance(value, list) else [value]:
            values.append(str(item))
            if rule is not None and rule.kind is Kind.NAME:
                values += str(item).split()
    return values


class UnprotectedFieldError(Exception):
    """A record has a field that no rule covers. The message names the field, never its value.

    レコードに、どの規則にも当てはまらない項目がある。メッセージには項目名だけを書き、値は書かない。
    """

    def __init__(self, source: str, field_name: str) -> None:
        """Remember which source and field it was.

        どのソースのどの項目だったかを覚えておく。
        """
        super().__init__(f"no protection rule for field {field_name!r} of source {source!r}")
        self.source = source
        self.field_name = field_name


@dataclass(frozen=True)
class SecurityEvent:
    """Something the protection noticed that security staff should be able to count.

    保護の部品が気づいたことのうち、セキュリティの担当者が数えられるべきもの。
    """

    kind: str
    source: str
    field_name: str
    detail: str = ""


@dataclass
class ProtectedRecord:
    """The result of protecting one record.

    `fields` is safe to store and to pass on. `masks` gives a display form for each token in it.

    レコード1件を保護した結果。

    `fields` は保存してよく、先へ流してよい。`masks` は、その中の各トークンの表示用の形。
    """

    fields: dict[str, object]
    masks: dict[str, str] = field(default_factory=dict)
    events: list[SecurityEvent] = field(default_factory=list)


def flatten(record: dict, prefix: str = "") -> dict[str, object]:
    """A nested dict as a flat one with dotted names. Example: {"a": {"b": 1}} -> {"a.b": 1}.

    入れ子の辞書を、点でつないだ名前の平らな辞書にする。例: {"a": {"b": 1}} → {"a.b": 1}。
    """
    flat: dict[str, object] = {}
    for name, value in record.items():
        if isinstance(value, dict):
            flat.update(flatten(value, f"{prefix}{name}."))
        else:
            flat[f"{prefix}{name}"] = value
    return flat


class Protector:
    """Applies the rule tables: clear records in, protected records out.

    規則の表を当てる: 平文のレコードを受け取り、保護したレコードを返す。
    """

    def __init__(self, tokenizer: Tokenizer, vault: Vault, protect_text: ProtectText) -> None:
        """Take the three parts it works with: the tokenizer, the vault and the text protector.

        使う3つの部品を受け取る: トークンを作る部品、保管庫、文章を保護する部品。
        """
        self._tokenizer = tokenizer
        self._vault = vault
        self._protect_text = protect_text

    def protect(self, source: str, record: dict) -> ProtectedRecord:
        """Protect one record of `source`.

        In: the name of a source in `RULES` and one record as it arrived (it may be nested).
        Out: a `ProtectedRecord`. Empty values stay empty. Raises `UnprotectedFieldError` for a
        field without a rule, before anything of the record is returned.

        `source` のレコード1件を保護する。

        入力: `RULES` にあるソースの名前と、届いたままのレコード1件（入れ子でもよい）。
        出力: `ProtectedRecord`。空の値は空のまま。規則のない項目があれば、レコードの何も返さないうちに
        `UnprotectedFieldError` を出す。
        """
        rules = RULES[source]
        flat = flatten(record)
        for name in flat:
            if name not in rules:
                raise UnprotectedFieldError(source, name)

        result = ProtectedRecord(fields={})
        known: list[tuple[Kind, str]] = []
        texts: list[str] = []
        for name, value in flat.items():
            rule = rules[name]
            if value is None or value == "":
                if rule.action != "drop":
                    result.fields[name] = value
            elif rule.action == "keep":
                result.fields[name] = value
            elif rule.action == "drop":
                if rule.event:
                    result.events.append(SecurityEvent(rule.event, source, name))
            elif rule.action == "text":
                texts.append(name)
            elif rule.action == "known":
                known += [(rule.kind, str(item)) for item in value]
            elif rule.action == "beneficiary":
                self._beneficiary(name, str(value), result, known)
            else:
                kind = rule.kind or METHOD_KIND.get(str(flat.get(rule.method_field, "")).lower())
                if kind is None:
                    # An instrument of an unknown payment method: nothing is known about the value,
                    # so it is not kept in any form.
                    # 知らない決済手段の支払い手段: 値について何も分からないので、どの形でも残さない。
                    result.events.append(SecurityEvent("unknown_instrument_removed", source, name))
                    continue
                self._token(name, kind, str(value), result, known)
        # Text is protected last, when every sensitive value of the record is known.
        # 文章は最後に保護する。その時点で、レコードの機密の値がすべて分かっている。
        for name in texts:
            text = self._protect_text(str(flat[name]), known, strict=rules[name].strict)
            result.fields[name] = text.text
            result.masks.update(text.masks)
            result.events += [SecurityEvent(e.kind, source, name, e.detail) for e in text.events]
        return result

    def _token(self, name: str, kind: Kind, value: str, result: ProtectedRecord, known: list) -> None:
        """Replace one value by its token, add its clear parts, and store it in the vault if allowed.

        値1つをトークンに置き換え、平文の部分を足し、保管してよい種類なら保管庫に入れる。
        """
        protected = self._tokenizer.protect(kind, value)
        result.fields[name] = protected.token
        result.masks[protected.token] = protected.mask
        for part, part_value in protected.parts.items():
            result.fields[f"{name}_{part}"] = part_value
        if kind in VAULTED:
            self._vault.put(protected.token, kind, value)
        known.append((kind, value))

    def _beneficiary(self, name: str, value: str, result: ProtectedRecord, known: list) -> None:
        """Tokenise a receiving account: "account/IFSC" becomes two tokens, anything else a UPI token.

        The account number is tokenised on its own, so that the same account gives the same token
        when it appears in another field or inside a complaint.
        Example: "933139217795/KAVB0975257" -> x = "ACC_...", x_ifsc = "IFS_...", x_ifsc_bank = "KAVB".

        受け取り口座をトークンにする: 「口座/IFSC」は2つのトークンに、それ以外は UPI のトークンにする。

        口座番号は単独でトークンにする。同じ口座が別の項目や苦情の文中に出てきたとき、
        同じトークンになるようにするため。
        例: "933139217795/KAVB0975257" → x = "ACC_..."、x_ifsc = "IFS_..."、x_ifsc_bank = "KAVB"。
        """
        account, separator, ifsc = value.partition("/")
        if separator:
            self._token(name, Kind.ACCOUNT, account, result, known)
            self._token(f"{name}_ifsc", Kind.IFSC, ifsc, result, known)
        else:
            self._token(name, Kind.UPI, value, result, known)
