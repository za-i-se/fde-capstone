"""Tokens: turn a sensitive value into a stable, meaningless stand-in.

A token is a type prefix plus the first 80 bits of HMAC-SHA256(key, type + normalised value):

    PAN "4226 0592 6669 1076"          -> "PAN_k4zq7n2m5x3wc6ta"
    email "Owen.Gandhi@mail.example"   -> "EML_..."   (same token as "owen.gandhi@mail.example")

Why a keyed hash:
  - the same value always gives the same token, in every source, so records can still be linked
    (SEC-13, SEC-14); no lookup table is needed to tokenise;
  - without the key a token cannot be reversed, and it cannot be guessed either. An unkeyed hash of
    a card number can: there are few enough card numbers to try them all.

A value is normalised before it is hashed, so that different spellings of the same value agree.
Alongside the token, a few harmless parts are kept in clear because analysis needs them: the BIN
and last four digits of a card, the bank code of an IFSC, and for an IP address a second token
that is shared by every address in the same subnet (SEC-10, SEC-15).

Family tokens. A token hides everything, also that two values are almost the same. Fraud rings
are linked by exactly that: addresses in one subnet, devices whose fingerprints differ only at the
end, accounts registered with numbered email addresses and consecutive phone numbers. The brief
asks for a subnet token for this reason. The same idea is applied to three more values: each gets
a second token made from the part that look-alike values share.

    IP address    "100.66.203.9"                    -> NET_ token of "100.66.203.0"
    device        "01a3b187a460d3740922f9130b6e..." -> DVF_ token of its first 24 characters
    email         "manne.trading14@mail.example"    -> EMS_ token of "manne.trading@mail.example"
    phone         "+916478754014"                   -> PHB_ token of "+9164787540" (a block of 100)

A family token is a keyed hash like any other: it cannot be turned back, and it is never stored in
the vault. What it reveals is that two values belong together, nothing about the values.

トークン: 機密の値を、変わらない、意味のない代わりの値にする。

トークンは、種類の接頭辞 + HMAC-SHA256(鍵, 種類 + 正規化した値) の先頭 80 ビット（上の例）。

鍵つきハッシュにする理由:
  - 同じ値は、どのソースでも必ず同じトークンになるので、レコードをつなげられる（SEC-13、SEC-14）。
    トークンを作るのに対応表は要らない
  - 鍵がなければトークンを元に戻せず、当てることもできない。鍵のないハッシュだと、カード番号は
    当てられてしまう（取りうる番号が少なく、すべて試せるため）

値はハッシュする前に正規化する。同じ値の書き方が違っても、同じトークンにするため。
トークンのほかに、分析に要る害のない部分だけを平文で残す: カードの BIN と下4桁、IFSC の銀行コード、
IP アドレスでは、同じサブネットの全アドレスが共有する2つ目のトークン（SEC-10、SEC-15）。

系列トークン。トークンはすべてを隠す。2つの値が「ほとんど同じ」であることも隠してしまう。
不正グループをつなぐのは、まさにその「ほとんど同じ」: 同じサブネットのアドレス、末尾だけが違う
端末の指紋、番号つきのメールアドレスと連番の電話番号で登録したアカウント。課題文がサブネットトークンを
求めているのは、このため。同じ考え方を、あと3つの値にも当てはめる: 似た値が共有している部分から、
2つ目のトークンを作る（上の表）。

系列トークンも、ほかと同じ鍵つきハッシュ。元に戻せず、保管庫にも決して入れない。
分かるのは「2つの値が同じ系列に属する」ことだけで、値そのものについては何も分からない。
"""

import base64
import hashlib
import hmac
import ipaddress
import re
import unicodedata
from dataclasses import dataclass, field
from enum import StrEnum

import phonenumbers


class Kind(StrEnum):
    """The kinds of sensitive value. The value of each member is the prefix of its tokens.

    機密の値の種類。各メンバーの値が、そのトークンの接頭辞になる。
    """

    PAN = "PAN"
    EMAIL = "EML"
    PHONE = "PHN"
    NAME = "NAM"
    ADDRESS = "ADR"
    UPI = "UPI"
    ACCOUNT = "ACC"
    IFSC = "IFS"
    WALLET = "WAL"
    DEVICE = "DEV"
    IP = "IP"
    DEVICE_FAMILY = "DVF"
    EMAIL_STEM = "EMS"
    PHONE_BLOCK = "PHB"
    SUBNET = "NET"


# Kinds whose clear value is kept, encrypted, in the vault so that an entitled person can unmask it.
# A card number is not among them: this system has no use for the full number, and what it does
# not hold it cannot leak (ADR 0007). Device fingerprints and IP addresses are not needed in clear.
# 平文の値を暗号化して保管庫に残す種類。権限のある人がマスクを解除できるようにするため。
# カード番号は含めない。このシステムは全桁を使わず、持っていないものは漏らせない（ADR 0007）。
# 端末の指紋と IP アドレスは、平文で必要になることがない。
VAULTED = frozenset(
    {Kind.EMAIL, Kind.PHONE, Kind.NAME, Kind.ADDRESS, Kind.UPI, Kind.ACCOUNT, Kind.IFSC, Kind.WALLET}
)
MIN_KEY_BYTES = 32
# What look-alike values share. Device fingerprints of one family have the same first characters;
# phone numbers bought in one batch differ in their last digits.
# 似た値が共有している部分。同じ系列の端末の指紋は、先頭の文字が同じ。
# まとめて手に入れた電話番号は、末尾の桁だけが違う。
DEVICE_FAMILY_CHARS = 24
PHONE_BLOCK_DIGITS_DROPPED = 2
EMAIL_STEM_MIN_LETTERS = 3
TOKEN_BYTES = 10
DEFAULT_PHONE_REGION = "IN"


@dataclass(frozen=True)
class Protected:
    """What is kept of one sensitive value: its token, a mask for display and harmless clear parts.

    `parts` holds, by name: "bin" and "last4" for a card, "bank" for an IFSC, "subnet" for an IP.

    機密の値1つについて残すもの: トークン、表示用のマスク、害のない平文の部分。

    `parts` には名前つきで入る: カードは "bin" と "last4"、IFSC は "bank"、IP は "subnet"。
    """

    kind: Kind
    token: str
    mask: str
    parts: dict[str, str] = field(default_factory=dict)


def normalise(kind: Kind, value: str) -> str:
    """Bring a value to one spelling, so that the same value always gives the same token.

    Examples: PAN "4226 0592-6669 1076" -> "4226059266691076"; email " Owen@Mail.Example " ->
    "owen@mail.example"; phone "08946 840087" -> "+918946840087"; name "Vedant  DOCTOR" ->
    "vedant doctor"; address "H.No. 12, Arya Chowk" -> "h no 12 arya chowk".

    値の書き方を1つにそろえる。同じ値が必ず同じトークンになるようにするため。

    例: カード番号 "4226 0592-6669 1076" → "4226059266691076"、メール " Owen@Mail.Example " →
    "owen@mail.example"、電話 "08946 840087" → "+918946840087"、氏名 "Vedant  DOCTOR" →
    "vedant doctor"、住所 "H.No. 12, Arya Chowk" → "h no 12 arya chowk"。
    """
    text = unicodedata.normalize("NFKC", value).strip()
    if kind in (Kind.PAN, Kind.ACCOUNT):
        return re.sub(r"\D", "", text) or text
    if kind in (Kind.EMAIL, Kind.UPI, Kind.DEVICE):
        return text.lower()
    if kind is Kind.IFSC:
        return text.upper()
    if kind is Kind.PHONE:
        return _phone(text)
    if kind is Kind.NAME:
        return " ".join(text.casefold().split())
    if kind is Kind.ADDRESS:
        return " ".join(re.sub(r"[^\w]+", " ", text.casefold()).split())
    if kind in (Kind.IP, Kind.SUBNET):
        # "059.45.101.203" and "59.45.101.203" are one address; the standard parser refuses the first.
        # "059.45.101.203" と "59.45.101.203" は同じアドレス。標準の解析は、前者を受け付けない。
        if re.fullmatch(r"\d{1,3}(?:\.\d{1,3}){3}", text):
            text = ".".join(str(int(part)) for part in text.split("."))
        try:
            return str(ipaddress.ip_address(text))
        except ValueError:
            return text
    return text


def _phone(text: str) -> str:
    """A phone number in international form (+91...); only its digits if it cannot be understood.

    電話番号を国番号つきの形（+91...）にする。解釈できないときは、数字だけを返す。
    """
    try:
        number = phonenumbers.parse(text, DEFAULT_PHONE_REGION)
    except phonenumbers.NumberParseException:
        return re.sub(r"\D", "", text) or text
    if not phonenumbers.is_possible_number(number):
        return re.sub(r"\D", "", text) or text
    return phonenumbers.format_number(number, phonenumbers.PhoneNumberFormat.E164)


def mask(kind: Kind, value: str) -> str:
    """A display form that shows a person which value it is without showing the value.

    Examples: name "Vedant Doctor" -> "V*** D***"; email -> "v***@mail.example";
    phone -> "+91******0087"; card -> "422605******1076"; account -> "********6805".

    人が「どの値か」を見分けられるが、値そのものは見えない表示の形。

    例: 氏名 "Vedant Doctor" → "V*** D***"、メール → "v***@mail.example"、
    電話 → "+91******0087"、カード → "422605******1076"、口座 → "********6805"。
    """
    text = normalise(kind, value)
    if kind is Kind.NAME:
        return " ".join(f"{word[0].upper()}***" for word in text.split()) or "***"
    if kind in (Kind.EMAIL, Kind.UPI):
        local, _, domain = text.partition("@")
        return f"{local[:1]}***@{domain}" if domain else f"{local[:1]}***"
    if kind is Kind.PHONE:
        return f"{text[:3]}******{text[-4:]}" if len(text) >= 8 else "******"
    if kind is Kind.PAN:
        return f"{text[:6]}******{text[-4:]}" if len(text) >= 12 else "******"
    if kind in (Kind.ACCOUNT, Kind.WALLET):
        return f"********{text[-4:]}" if len(text) >= 6 else "********"
    if kind is Kind.IFSC:
        return f"{text[:4]}*******"
    return f"[{kind.name.lower()}]"


class Tokenizer:
    """Makes tokens with one secret key. Holds no state besides the key and stores no value.

    トークンを1つの秘密の鍵で作る。鍵のほかに状態を持たず、値を保存しない。
    """

    def __init__(self, key: bytes) -> None:
        """Take the HMAC key. A short key is refused, because a guessable key undoes the protection.

        HMAC の鍵を受け取る。短い鍵は拒否する。推測できる鍵では保護にならないため。
        """
        if len(key) < MIN_KEY_BYTES:
            raise ValueError(f"the token key must be at least {MIN_KEY_BYTES} bytes long")
        self._key = key

    def token(self, kind: Kind, value: str) -> str:
        """The token of a value: prefix + "_" + 16 characters. Same kind and value, same token.

        The kind is part of what is hashed, so the same digits as a card and as an account give
        two unrelated tokens.

        値のトークン: 接頭辞 + "_" + 16 文字。種類と値が同じなら、同じトークンになる。

        種類もハッシュの対象に含めるので、同じ数字でも、カードと口座では無関係なトークンになる。
        """
        message = f"{kind.value}\x1f{normalise(kind, value)}".encode()
        digest = hmac.new(self._key, message, hashlib.sha256).digest()[:TOKEN_BYTES]
        return f"{kind.value}_{base64.b32encode(digest).decode().lower()}"

    def protect(self, kind: Kind, value: str) -> Protected:
        """Everything that is kept of a value: the token, the mask and the harmless clear parts.

        Example: protect(Kind.IP, "100.66.203.9").parts == {"subnet": "NET_..."}; every address in
        100.66.203.0/24 has that same subnet token.

        値について残すものすべて: トークン、マスク、害のない平文の部分。

        例: protect(Kind.IP, "100.66.203.9").parts == {"subnet": "NET_..."}。
        100.66.203.0/24 のアドレスはどれも、同じサブネットトークンを持つ。
        """
        text = normalise(kind, value)
        parts: dict[str, str] = {}
        if kind is Kind.PAN and len(text) >= 12:
            parts = {"bin": text[:6], "last4": text[-4:]}
        elif kind is Kind.IFSC:
            parts = {"bank": text[:4]}
        elif kind is Kind.IP:
            subnet = self.subnet_of(text)
            parts = {"subnet": self.token(Kind.SUBNET, subnet)} if subnet else {}
        elif kind is Kind.DEVICE and len(text) > DEVICE_FAMILY_CHARS:
            parts = {"family": self.token(Kind.DEVICE_FAMILY, text[:DEVICE_FAMILY_CHARS])}
        elif kind is Kind.EMAIL:
            stem = self.email_stem_of(text)
            parts = {"stem": self.token(Kind.EMAIL_STEM, stem)} if stem else {}
        elif kind is Kind.PHONE and text.startswith("+") and len(text) >= 10:
            parts = {"block": self.token(Kind.PHONE_BLOCK, text[:-PHONE_BLOCK_DIGITS_DROPPED])}
        return Protected(kind, self.token(kind, value), mask(kind, value), parts)

    @staticmethod
    def email_stem_of(email: str) -> str | None:
        """What numbered look-alike addresses share: the address without the digits before the "@".

        Example: "manne.trading14@mail.example" -> "manne.trading@mail.example". None when too few
        letters are left to mean anything ("12345@mail.example" has no stem).

        番号つきの似たアドレスが共有している部分: "@" より前から数字を除いたアドレス。

        例: "manne.trading14@mail.example" → "manne.trading@mail.example"。残る文字が少なすぎて
        意味を持たないときは None（"12345@mail.example" には幹がない）。
        """
        local, separator, domain = email.partition("@")
        letters = re.sub(r"\d+", "", local)
        if not separator or len(re.sub(r"[^a-z]", "", letters)) < EMAIL_STEM_MIN_LETTERS:
            return None
        return f"{letters}@{domain}"

    @staticmethod
    def subnet_of(ip: str) -> str | None:
        """The subnet an address belongs to: /24 for IPv4, /64 for IPv6; None if it is not an address.

        Example: "100.66.203.9" -> "100.66.203.0".

        アドレスが属するサブネット: IPv4 は /24、IPv6 は /64。アドレスでなければ None。

        例: "100.66.203.9" → "100.66.203.0"。
        """
        try:
            address = ipaddress.ip_address(ip)
        except ValueError:
            return None
        prefix = 24 if address.version == 4 else 64
        return str(ipaddress.ip_network(f"{address}/{prefix}", strict=False).network_address)
