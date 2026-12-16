"""Protect free text: complaints, emails, evidence text, OCR output and log messages.

Free text can hold any sensitive value anywhere. Every text goes through the same steps:

  1. secrets            API keys, bearer tokens, passwords, private keys  -> removed, event raised
  2. card data          card numbers (checked with the Luhn digit)        -> PAN token
                        CVV and expiry next to their label                -> removed
  3. known values       values of the same record's structured fields     -> their token
  4. patterns           email, UPI ID, phone, IP, IFSC, bank account, wallet ID, device
                        fingerprint, postal address                        -> their token
  5. detector           what a trained model finds (names, more phones)   -> their token
  6. repeats            a name found by step 4 or 5, wherever else it is written -> same token
  7. strict only        what still looks like a damaged identifier, email or IP     -> removed

Step 7 is used for text read by OCR. OCR misreads a character or two of a long value or puts a
space into it ("viraj.kohli87351 @mail.example", "100.67.1 77.164", a fingerprint with one wrong
letter). The damaged value then matches no pattern and would be stored almost in clear. In strict
mode the rule is: when in doubt, remove. Words that mix letters and digits, long runs of digits,
email addresses with a space at the "@" and dotted numbers with stray spaces or commas are taken
out. Some harmless words are lost with them; that is the price of not trusting the characters.

Steps 1 to 4 and 6 are plain rules written here. Step 5 is optional and comes from outside (Microsoft
Presidio, see presidio_detector.py), so that this module can be imported without loading a
language model. All findings are collected on the original text first; where two overlap, the
earlier step wins, and then each span is replaced.

A value is replaced by the token that `Tokenizer` gives it, so an email address inside a complaint
gets the same token as the same address in a transaction (SEC-13, SEC-14). Removed things leave a
marker such as "[CVV removed]".

No step can find everything. What is missed is measured with the planted values and reported as
the leak rate; it is never assumed to be zero.

自由な文章を保護する: 苦情、メール、証拠の文章、OCR の出力、ログのメッセージ。

自由な文章には、どんな機密の値がどこに入っているか分からない。どの文章も同じ段を通す（上の表）:
1. シークレット（取り除き、イベントを出す）、2. カードのデータ（番号はトークンに、CVV と有効期限は
取り除く）、3. 同じレコードの決まった項目にある値、4. パターン（メール、UPI、電話、IP、IFSC、口座、
ウォレット、端末の指紋、住所、ラベルつきの氏名）、5. 学習済みのモデルが見つけるもの（氏名など）、
6. 4・5 段で見つけた氏名が、ほかの場所にも書かれている箇所（同じトークンにする）、
7.（strict のときだけ）壊れた識別子・メール・IP にまだ見えるもの（取り除く）。

7 段目は、OCR で読んだ文章に使う。OCR は、長い値の1〜2文字を読み間違えたり、途中に空白を入れたり
する（"viraj.kohli87351 @mail.example"、"100.67.1 77.164"、1文字違う指紋）。壊れた値は
どのパターンにも合わなくなり、ほとんど平文のまま保存されてしまう。strict での決まりは
「疑わしければ取り除く」: 文字と数字が混ざった語、数字の長い並び、"@" のところに空白が入った
メールアドレス、空白やカンマが紛れ込んだ点区切りの数字を取り除く。害のない語も一緒に失われるが、
それは、文字を信用しないことの代償。

1〜4 と 6 は、ここに書いた単純な規則。5 は省略でき、外から渡す（Microsoft Presidio。
presidio_detector.py を参照）。そのため、このモジュールは言語モデルを読み込まずに import できる。
見つけたものは、まず元の文章の上で全部集める。重なったときは前の段が勝ち、そのあとで置き換える。

値は `Tokenizer` が作るトークンに置き換える。だから、苦情の文中のメールアドレスは、取引にある同じ
アドレスと同じトークンになる（SEC-13、SEC-14）。取り除いたものには "[CVV removed]" のような目印を残す。

どの段も、すべてを見つけることはできない。見落としは、仕込んだ値で測り、漏えい率として報告する。
ゼロだと決めつけない。
"""

import re
from collections.abc import Sequence
from dataclasses import dataclass, field
from typing import Protocol

from riskcopilot.protection.tokens import VAULTED, Kind, Tokenizer
from riskcopilot.protection.vault import Vault

# Step numbers double as priorities: where two findings overlap, the lower number wins.
# 段の番号は、そのまま優先順位になる。見つけたものが重なったら、番号の小さいほうが勝つ。
SECRET, CARD, KNOWN, PATTERN, DETECTOR, REPEAT, LEFTOVER = 1, 2, 3, 4, 5, 6, 7
# 7. What strict mode removes. Our own record IDs ("T-0004341", "ORD-1950417", "TRK7787321375")
# are left alone: the part after a hyphen is not looked at, and tracking numbers are excepted.
# 7. strict で取り除くもの。こちらのレコードの ID（"T-0004341"、"ORD-1950417"、"TRK7787321375"）には
# 手を付けない: ハイフンのあとは見ず、追跡番号は例外にしてある。
LEFTOVERS = [
    # an email address with a space at the "@" / "@" のところに空白が入ったメールアドレス
    re.compile(r"[\w.+\-]{2,}(?:\s+@\s*|\s*@\s+)[\w\-]+(?:\.[\w\-]+)+"),
    # four or more groups of digits separated by dots, commas or stray spaces; not an amount
    # 点・カンマ・紛れ込んだ空白で区切られた、4つ以上の数字のまとまり。金額は除く
    re.compile(r"(?<![\d.,])(?<!Rs\. )\d{1,3}(?:(?:\s?[.,]\s?|\s)\d{1,3}){3,5}(?![\d])"),
    # a word of four or more characters that mixes letters and digits
    # 文字と数字が混ざった、4文字以上の語
    re.compile(r"(?<![\w\-])(?!TRK\d+\b)(?=[0-9A-Za-z]*\d)(?=[0-9A-Za-z]*[A-Za-z])[0-9A-Za-z]{4,}(?!\w)"),
    # a run of eight or more digits / 8桁以上の数字の並び
    re.compile(r"(?<![\w\-])\d{8,}(?!\w)"),
]

# 1. Secrets. Each entry: (kind of secret, pattern, the group that holds the secret itself).
# 1. シークレット。各項目は（シークレットの種類、パターン、シークレットそのものが入るグループ）。
SECRET_PATTERNS = [
    (
        "private_key",
        re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----.*?-----END [A-Z ]*PRIVATE KEY-----", re.S),
        0,
    ),
    ("api_key", re.compile(r"\b[a-z]{2,6}_(?:live|test|prod)_[A-Za-z0-9]{16,}\b"), 0),
    ("api_key", re.compile(r"(?i)\b(?:x-)?api[-_ ]?key\b\s*(?:is|[:=])\s*([A-Za-z0-9._\-]{12,})"), 1),
    ("bearer_token", re.compile(r"(?i)\bbearer\s+([A-Za-z0-9._~+/=\-]{16,})"), 1),
    ("password", re.compile(r"(?i)\b(?:password|passwd|pwd)\b\s*(?:is|[:=])?\s*([^\s,;]{6,})"), 1),
]
# 2. Card data. A card number is 13 to 19 digits. People and file converters write it in many ways,
# and a way the pattern does not know leaves the number in clear (docs/vuln/report.md, finding 1):
#   - in one piece, or with one space (of any kind) or one hyphen between digits;
#   - in groups (4-4-4-4, 4-4-4-4-3, 4-6-5) with up to three characters between the groups: spaces,
#     a line break, a dot, a slash, an underscore;
#   - with characters between the digits that take no room on the page (zero width);
#   - in the digits of another script (full-width digits; `\d` matches them).
# A number may end a sentence, so a full stop after it is allowed unless more digits follow.
# 2. カードのデータ。カード番号は 13〜19 桁。人やファイルの変換は、いろいろな書き方をする。パターンが
# 知らない書き方だと、番号が平文のまま残る（docs/vuln/report.md の指摘 1）:
#   - 続けて書く。または、数字のあいだに空白（種類を問わず）かハイフンを1つ
#   - 組に分けて書く（4-4-4-4、4-4-4-4-3、4-6-5）。組のあいだは3文字まで: 空白、改行、点、
#     スラッシュ、下線
#   - 数字のあいだに、紙面で幅を取らない文字（ゼロ幅）
#   - ほかの文字体系の数字（全角の数字。`\d` はこれにも一致する）
# 数字が文の終わりに来ることもあるので、直後の句点は許す（そのあとに数字が続く場合を除く）。
_UNSEEN = "\u200b\u200c\u200d\u2060\ufeff\u00ad"
_HYPHENS = "\u2010-\u2015-"
_GAP = rf"[{_UNSEEN}]*[ \t\u00a0\u2007\u2009\u202f\u3000{_HYPHENS}]?[{_UNSEEN}]*"
CARD_NUMBER = re.compile(rf"(?<!\d)(?<!\d\.)\d(?:{_GAP}\d){{12,18}}(?!\d|\.\d)")
_BREAK = rf"[\s._/{_UNSEEN}{_HYPHENS}]{{0,3}}"
CARD_IN_GROUPS = re.compile(
    rf"(?<![\d.])(?:\d{{4}}(?:{_BREAK}\d{{4}}){{2,3}}(?:{_BREAK}\d{{1,3}})?|"
    rf"\d{{4}}{_BREAK}\d{{6}}{_BREAK}\d{{5}})(?!\d|\.\d)"
)
# A verification value next to its label, in English or Japanese. It must never be stored.
# ラベルの横にあるセキュリティコード（英語か日本語）。これは、決して保存してはいけない。
CVV = re.compile(
    r"(?i)(?:(?<![A-Za-z])(?:cvv[2２]?|cvc[2２]?|cid|security code|card code)(?![A-Za-z])|"
    r"セキュリティ\s?コード|セキュリティ番号)"
    r"\D{0,12}?(\d{3,4})(?!\d)"
)
EXPIRY = re.compile(r"(?i)\bexp(?:iry|ires|iration)?\b(?: date)?\D{0,12}?(\d{2}\s?/\s?\d{2,4})\b")
# 4. Patterns, tried in this order. An email has a dot after the "@"; a UPI ID has none.
# 4. パターン。この順に試す。メールは "@" のあとに点があり、UPI ID にはない。
EMAIL = re.compile(r"[A-Za-z0-9._%+\-]+@[A-Za-z0-9\-]+(?:\.[A-Za-z0-9\-]+)+")
UPI = re.compile(r"(?<![\w.@])[A-Za-z0-9._\-]{2,}@[A-Za-z]{3,}(?![\w.@\-])")
PHONE = re.compile(r"(?<![\w+])(?:\+91[\s\-]?|0)?[6-9]\d{4}[\s\-]?\d{5}(?!\d)")
IPV4 = re.compile(r"(?<!\d)(?<!\d\.)(?:\d{1,3}\.){3}\d{1,3}(?!\d|\.\d)")
IFSC = re.compile(r"\b[A-Z]{4}0[A-Z0-9]{6}\b")
WALLET = re.compile(r"\bWLT\d{10}\b")
DEVICE = re.compile(r"(?<![0-9a-f])[0-9a-f]{32}(?![0-9a-f])")
# A bank account is a long number that is called an account nearby, or that stands before an IFSC.
# 銀行口座は、近くで「口座」と呼ばれている長い数字か、IFSC の直前にある長い数字。
ACCOUNT_WITH_IFSC = re.compile(r"(?<!\d)(\d{9,18})(?=\s?/\s?[A-Z]{4}0[A-Z0-9]{6}\b)")
ACCOUNT_BY_LABEL = re.compile(
    r"(?i)\b(?:account|acct|a/c)\b(?:\s+(?:number|no\.?|ending|is))*\D{0,12}?(\d{9,18})(?!\d)"
)
# An Indian postal address: house number, street, town and a six-digit PIN code.
# インドの住所: 番地、通り、町、6桁の郵便番号（PIN コード）。
ADDRESS = re.compile(
    r"(?:\b(?:H\.?\s?No\.?|House No\.?|Flat(?: No\.?)?|Plot(?: No\.?)?)\s*)?"
    r"(?<![\w/])\d{1,4}(?:/\d{1,4})?,\s[^,\n]{2,40},\s[A-Za-z][A-Za-z .\-\u2013]{1,30}[- ]\d{6}\b"
)
# A name that follows a label, as in the fields of a form or a document: "Customer: Vedant Doctor".
# ラベルのあとに続く氏名。書類の記入欄のような書き方: "Customer: Vedant Doctor"。
LABELLED_NAME = re.compile(
    r"(?im)^[ \t]*(?:customer(?: name)?|account holder|card ?holder|delivered to|received by|recipient|name)"
    r"[ \t]*:[ \t]*([^\s(|,:][^\n(|,:]{1,58}[^\s(|,:])"
)
PATTERNS: list[tuple[Kind, re.Pattern, int]] = [
    (Kind.EMAIL, EMAIL, 0),
    (Kind.UPI, UPI, 0),
    (Kind.IFSC, IFSC, 0),
    (Kind.ACCOUNT, ACCOUNT_WITH_IFSC, 1),
    (Kind.ACCOUNT, ACCOUNT_BY_LABEL, 1),
    (Kind.WALLET, WALLET, 0),
    (Kind.DEVICE, DEVICE, 0),
    (Kind.ADDRESS, ADDRESS, 0),
    (Kind.PHONE, PHONE, 0),
    (Kind.IP, IPV4, 0),
    (Kind.NAME, LABELLED_NAME, 1),
]


@dataclass(frozen=True)
class Span:
    """A stretch of text that a detector takes for a sensitive value of some kind.

    検出の部品が、ある種類の機密の値だと判断した、文章の一部分。
    """

    start: int
    end: int
    kind: Kind


class Detector(Protocol):
    """Anything that can point at sensitive values in a text (step 5).

    文章の中の機密の値を指し示せるもの（5 段目）。
    """

    def detect(self, text: str) -> list[Span]:
        """The spans this detector found in `text`.

        この部品が `text` の中で見つけた範囲。
        """
        ...


@dataclass(frozen=True)
class TextEvent:
    """Something found in a text that security staff should be able to count.

    Kinds: "secret_removed" (detail: which kind of secret), "card_number_in_text", "cvv_removed",
    and "unreadable_values_removed" (detail: how many; one event per text). The last one marks a
    document that a person should compare with its original image.

    文章の中で見つかったもののうち、セキュリティの担当者が数えられるべきもの。

    種類: "secret_removed"（detail にシークレットの種類）、"card_number_in_text"、"cvv_removed"、
    "unreadable_values_removed"（detail に個数。文章1つにつきイベント1件）。最後のものは、
    人が元の画像と見比べるべき文書の印になる。
    """

    kind: str
    detail: str = ""


@dataclass
class TextResult:
    """The result of protecting one text.

    `text` is safe to store and pass on. `masks` gives the display form of each token in it.
    `found` counts what was replaced, by step and kind, for the measurement of each step.

    文章1つを保護した結果。

    `text` は保存してよく、先へ流してよい。`masks` は、その中の各トークンの表示用の形。
    `found` は、何を置き換えたかを段と種類ごとに数えたもの。段ごとの効き目を測るのに使う。
    """

    text: str
    masks: dict[str, str] = field(default_factory=dict)
    events: list[TextEvent] = field(default_factory=list)
    found: dict[str, int] = field(default_factory=dict)


@dataclass(frozen=True)
class _Finding:
    """One thing to replace: where it is, which step found it, and what to put there.

    置き換えるもの1つ: どこにあるか、どの段が見つけたか、何に置き換えるか。
    """

    start: int
    end: int
    step: int
    kind: Kind | None = None
    marker: str = ""
    event: TextEvent | None = None


def card_number_spans(text: str) -> list[tuple[int, int]]:
    """Where card numbers stand in a text: (start, end) of every 13 to 19 digits that pass the Luhn check.

    Found however the number is written (see `CARD_NUMBER` and `CARD_IN_GROUPS`).
    Example: "card 4226.0592.6669.1076 was charged" -> [(5, 24)]; "order 4226059266691077" -> [].

    文章の中でカード番号がある場所: Luhn の検査に通る 13〜19 桁それぞれの (開始, 終了)。
    番号の書き方を問わず見つける（`CARD_NUMBER` と `CARD_IN_GROUPS` を参照）。
    """
    found = []
    for pattern in (CARD_NUMBER, CARD_IN_GROUPS):
        for match in pattern.finditer(text):
            digits = re.sub(r"\D", "", match.group())
            if 13 <= len(digits) <= 19 and is_luhn_valid(digits):
                found.append(match.span())
    # The two patterns can find the same number: of spans that overlap, the longer one is kept.
    # 2つのパターンが同じ番号を見つけることがある: 重なるものは、長いほうを残す。
    spans: list[tuple[int, int]] = []
    for start, end in sorted(set(found), key=lambda span: (span[0], span[0] - span[1])):
        if not spans or start >= spans[-1][1]:
            spans.append((start, end))
    return spans


def is_luhn_valid(digits: str) -> bool:
    """Whether a string of digits passes the Luhn check that every real card number passes.

    Example: "4226059266691076" -> True; "4226059266691077" -> False.

    数字の列が、本物のカード番号なら必ず通る Luhn の検査に通るかどうか。

    例: "4226059266691076" → True、"4226059266691077" → False。
    """
    total = 0
    for position, character in enumerate(reversed(digits)):
        digit = int(character)
        if position % 2 == 1:
            digit = digit * 2 - 9 if digit > 4 else digit * 2
        total += digit
    return total % 10 == 0


class TextProtector:
    """Protects free text with the five steps described at the top of this file.

    It is called like a function: `protector(text, known_values)`.

    このファイルの先頭に書いた5つの段で、自由な文章を保護する。

    関数のように呼ぶ: `protector(text, known_values)`。
    """

    def __init__(
        self,
        tokenizer: Tokenizer,
        vault: Vault,
        detector: Detector | None = None,
        not_names: Sequence[str] = (),
    ) -> None:
        """Take the tokenizer, the vault and, optionally, a detector for step 5.

        `not_names` lists texts that the detector must not turn into name tokens although they
        look like names to a model: the legal names of merchants ("Chaudhry Inc"). They are
        business data from the reference tables, and the copilot needs to read them.

        トークンを作る部品と保管庫を受け取る。5 段目の検出の部品は省略できる。

        `not_names` には、モデルには氏名に見えても、検出の部品が氏名のトークンにしてはいけない文字列を
        渡す: 加盟店の正式名称（"Chaudhry Inc"）。これは参照データにある事業者の情報で、
        コパイロットが読める必要がある。
        """
        self._tokenizer = tokenizer
        self._vault = vault
        self._detector = detector
        names = sorted({name for name in not_names if len(name) >= 3}, key=len, reverse=True)
        self._not_names = (
            re.compile(r"(?<!\w)(?:" + "|".join(map(re.escape, names)) + r")(?!\w)", re.IGNORECASE)
            if names
            else None
        )

    def __call__(self, text: str, known: Sequence[tuple[Kind, str]] = (), strict: bool = False) -> TextResult:
        """Protect one text.

        In: the clear text, the sensitive values of the same record's structured fields, and
        `strict` for text whose characters cannot be trusted (OCR): step 7 then removes what looks
        like the rest of an identifier.
        Out: a `TextResult`. Nothing of the clear text is logged or put into an error.

        文章1つを保護する。

        入力: 平文の文章、同じレコードの決まった項目にある機密の値、そして `strict`。
        `strict` は、文字を信用できない文章（OCR）に使う。7 段目が、識別子の残りに見えるものを取り除く。
        出力: `TextResult`。平文の文章は、ログにもエラーにも一切出さない。
        """
        if not text:
            return TextResult(text)
        findings = [*self._secrets(text), *self._card_data(text), *self._known(text, known, parts=True)]
        findings += _patterns(text)
        if self._detector is not None:
            kept = [m.span() for m in self._not_names.finditer(text)] if self._not_names else []
            findings += [
                _Finding(s.start, s.end, DETECTOR, s.kind)
                for s in self._detector.detect(text)
                if not (
                    s.kind is Kind.NAME
                    and (
                        # A name does not run over a line break; a model that says so has joined
                        # the end of one line to the start of the next.
                        # 氏名が改行をまたぐことはない。モデルがそう言うときは、ある行の終わりと
                        # 次の行の始まりをつなげてしまっている。
                        "\n" in text[s.start : s.end]
                        or _is_blanked_out(text[s.start : s.end])
                        or any(s.start < end and start < s.end for start, end in kept)
                    )
                )
            ]
        # Step 6: a name that was recognised in one place is replaced in every other place too.
        # 6 段目: ある場所で氏名だと分かったものは、ほかのすべての場所でも置き換える。
        names = {
            text[f.start : f.end] for f in findings if f.kind is Kind.NAME and f.step in (PATTERN, DETECTOR)
        }
        repeats = self._known(text, [(Kind.NAME, name) for name in sorted(names)])
        findings += [_Finding(f.start, f.end, REPEAT, f.kind) for f in repeats]
        if strict:
            findings += [
                _Finding(m.start(), m.end(), LEFTOVER, marker="[unreadable value removed]")
                for pattern in LEFTOVERS
                for m in pattern.finditer(text)
            ]
        return self._replace(text, _without_overlaps(findings))

    @staticmethod
    def _secrets(text: str) -> list[_Finding]:
        """Step 1: secrets. They are removed, not tokenised: nobody needs to see one again.

        1 段目: シークレット。トークンにはせず、取り除く。誰も見直す必要がないため。
        """
        return [
            _Finding(
                match.start(group),
                match.end(group),
                SECRET,
                marker=f"[SECRET:{name} removed]",
                event=TextEvent("secret_removed", name),
            )
            for name, pattern, group in SECRET_PATTERNS
            for match in pattern.finditer(text)
        ]

    @staticmethod
    def _card_data(text: str) -> list[_Finding]:
        """Step 2: card numbers that pass the Luhn check, and a CVV or expiry next to its label.

        2 段目: Luhn の検査に通るカード番号と、ラベルの横にある CVV・有効期限。
        """
        found = []
        for start, end in card_number_spans(text):
            event = TextEvent("card_number_in_text")
            found.append(_Finding(start, end, CARD, Kind.PAN, event=event))
        for match in CVV.finditer(text):
            event = TextEvent("cvv_removed")
            found.append(_Finding(match.start(1), match.end(1), CARD, marker="[CVV removed]", event=event))
        for match in EXPIRY.finditer(text):
            found.append(_Finding(match.start(1), match.end(1), CARD, marker="[card expiry removed]"))
        return found

    @staticmethod
    def _known(text: str, known: Sequence[tuple[Kind, str]], parts: bool = False) -> list[_Finding]:
        """Step 3: the record's own values, wherever they are written out in the text.

        Matching ignores case and treats any run of spaces as one, so "vedant  doctor" is found
        when the record says "Vedant Doctor". With `parts`, each word of a known name of two words
        or more is also found on its own, written with its capital ("Dear Vedant", "Mr Doctor"):
        a first name alone was what the leak measurement still found. A word of fewer than three
        letters is left, and so is the word in lower case ("my doctor"), which is ordinary text.

        3 段目: そのレコード自身の値が、文章の中にそのまま書かれている箇所。

        大文字小文字を区別せず、空白の連続は1つとして比べる。レコードに "Vedant Doctor" とあれば、
        "vedant  doctor" も見つかる。`parts` のときは、2語以上の既知の氏名の各語も、大文字で始まる
        形で単独に書かれていれば見つける（"Dear Vedant"、"Mr Doctor"）。漏れの測定でまだ残っていたのは、
        名だけの呼びかけだったため。3文字未満の語と、小文字の語（"my doctor"）は、ふつうの文として残す。
        """
        found = []
        for kind, value in known:
            words = [re.escape(word) for word in value.split()]
            if not words or len(value.strip()) < 4:
                continue
            pattern = re.compile(r"(?<!\w)" + r"\s+".join(words) + r"(?!\w)", re.IGNORECASE)
            found += [_Finding(match.start(), match.end(), KNOWN, kind) for match in pattern.finditer(text)]
            if parts and kind is Kind.NAME and len(words) > 1:
                for word in value.split():
                    if len(word) < 3 or not word[0].isalpha():
                        continue
                    capital = word[0].upper() + word[1:].lower()
                    either = re.escape(capital) + "|" + re.escape(word.upper())
                    alone = re.compile(r"(?<!\w)(?:" + either + r")(?!\w)")
                    found += [_Finding(m.start(), m.end(), KNOWN, kind) for m in alone.finditer(text)]
        return found

    def _replace(self, text: str, findings: list[_Finding]) -> TextResult:
        """Build the protected text: each finding becomes its token or its marker.

        保護した文章を組み立てる: 見つけたものを、それぞれトークンか目印に置き換える。
        """
        result = TextResult(text="")
        pieces = []
        position = 0
        for finding in findings:
            pieces.append(text[position : finding.start])
            if finding.kind is None:
                pieces.append(finding.marker)
                label = f"{finding.step}:removed"
            else:
                value = text[finding.start : finding.end]
                protected = self._tokenizer.protect(finding.kind, value)
                if finding.kind in VAULTED:
                    self._vault.put(protected.token, finding.kind, value)
                result.masks[protected.token] = protected.mask
                pieces.append(protected.token)
                label = f"{finding.step}:{finding.kind.name}"
            if finding.event:
                result.events.append(finding.event)
            result.found[label] = result.found.get(label, 0) + 1
            position = finding.end
        result.text = "".join([*pieces, text[position:]])
        unreadable = result.found.get(f"{LEFTOVER}:removed", 0)
        if unreadable:
            # One event per text, with the count and never the values: the list of these events is
            # the list of documents to check against their original.
            # 文章1つにつきイベント1件。個数だけを持ち、値は持たない。このイベントの一覧が、
            # 元の画像と見比べるべき文書の一覧になる。
            result.events.append(TextEvent("unreadable_values_removed", str(unreadable)))
        return result


def _patterns(text: str) -> list[_Finding]:
    """Step 4: everything the patterns of `PATTERNS` match in `text`.

    4 段目: `PATTERNS` のパターンが `text` の中で一致したものすべて。
    """
    return [
        _Finding(match.start(group), match.end(group), PATTERN, kind)
        for kind, pattern, group in PATTERNS
        for match in pattern.finditer(text)
        if kind is not Kind.IP or _is_ip(match.group(group))
    ]


def redact(text: str) -> str:
    """Blank out whatever steps 1, 2 and 4 recognise, without making tokens.

    This is the safety net for our own log lines and error messages (LEAK-03). It needs no key,
    no vault and no language model, so it is fast and can run on every log record. Names are not
    recognised here; the rule for logs is to write IDs and tokens, never values.
    Example: "retry for v@mail.example from 100.66.203.9" -> "retry for [email redacted] from [ip redacted]".

    1・2・4 段が見分けるものを、トークンにせずに伏せる。

    自分のアプリのログとエラーメッセージのための安全網（LEAK-03）。鍵も保管庫も言語モデルも要らないので
    速く、ログの1行ごとに動かせる。氏名はここでは見分けられない。ログの決まりは「値を書かず、
    ID とトークンを書く」こと。
    例: "retry for v@mail.example from 100.66.203.9" → "retry for [email redacted] from [ip redacted]"。
    """
    findings = [*TextProtector._secrets(text), *TextProtector._card_data(text), *_patterns(text)]
    pieces = []
    position = 0
    for finding in _without_overlaps(findings):
        marker = finding.marker or f"[{finding.kind.name.lower()} redacted]"
        pieces += [text[position : finding.start], marker]
        position = finding.end
    return "".join([*pieces, text[position:]])


# What protection itself leaves in a text: a token, a marker such as "[CVV removed]", a blanked-out "XXXX".
# 保護そのものが文章に残すもの: トークン、"[CVV removed]" のような印、"XXXX" の伏せ字。
_PROTECTED_FORM = re.compile(
    r"\b[A-Z]{2,3}_[a-z2-7]{16}\b|\[(?:SECRET:)?[A-Za-z_ ]+ (?:removed|redacted)\]|X{2,}"
)


def remaining_shapes(text: str) -> list[str]:
    """The kinds of sensitive-looking values still visible in a text that should already be protected.

    This is the check at the doors that protected text leaves through (the search index, the
    language model). It uses the recognisers of `redact`. Tokens, markers and blanked-out marks
    are first replaced by dots, so that what protection itself left behind is never counted.
    Example: "Name: NAM_cgsoffsq6iz3wimb, call +91 98765 43210" -> ["phone"];
    "Name: NAM_cgsoffsq6iz3wimb" -> [].

    すでに保護されているはずの文章に、まだ見えている、機密らしい値の種類を返す。

    保護した文章が出ていく出口（検索の索引、言語モデル）での検査。見分け方は `redact` と同じ。
    トークン、印、伏せ字は、先に点に置き換える。保護そのものが残したものを、数えないようにするため。
    """
    plain = _PROTECTED_FORM.sub(lambda match: "\u00b7" * len(match.group()), text)
    findings = [*TextProtector._secrets(plain), *TextProtector._card_data(plain), *_patterns(plain)]
    return [
        finding.kind.name.lower() if finding.kind else "secret_or_card_data"
        for finding in _without_overlaps(findings)
        if re.search(r"[A-Za-z]|\d", plain[finding.start : finding.end])
    ]


def _is_blanked_out(candidate: str) -> bool:
    """Whether a span holds nothing but a redaction mark such as "XXXX XXXX".

    Public complaint texts arrive with names already blanked out. A model rightly sees a name in
    that place, but there is no value left to protect, and a token for "XXXX" would only add noise.

    その範囲が "XXXX XXXX" のような伏せ字だけでできているかどうか。

    公開されている苦情の文章は、氏名がすでに伏せ字になって届く。モデルがそこを氏名だと見るのは正しいが、
    守るべき値はもう残っていない。"XXXX" のトークンを作っても、雑音が増えるだけ。
    """
    words = re.findall(r"[A-Za-z]{3,}", re.sub(r"X{2,}", " ", candidate))
    return not words


def _is_ip(candidate: str) -> bool:
    """Whether four dotted numbers are really an IPv4 address (each part at most 255).

    Leading zeros are allowed ("059.45.101.203"): addresses are written that way inside host names.

    点で区切った4つの数字が、本当に IPv4 アドレスかどうか（各部分が 255 以下）。

    先頭のゼロは許す（"059.45.101.203"）。ホスト名の中では、アドレスがこう書かれることがある。
    """
    return all(int(part) <= 255 for part in candidate.split("."))


def _without_overlaps(findings: list[_Finding]) -> list[_Finding]:
    """Keep the findings that do not overlap a finding of an earlier step, sorted by position.

    Within one step the longer finding wins. Example: an API key "pgw_live_<32 hex digits>" is
    found by step 1, so step 4 does not also tokenise its hex part as a device fingerprint.

    前の段が見つけたものと重ならないものだけを残し、位置の順に並べる。

    同じ段の中では、長いほうが勝つ。例: API キー "pgw_live_<16 進 32 桁>" は 1 段目が見つけるので、
    4 段目がその 16 進の部分を端末の指紋としてトークンにすることはない。
    """
    kept: list[_Finding] = []
    for finding in sorted(findings, key=lambda f: (f.step, f.start - f.end, f.start)):
        if finding.end > finding.start and all(
            finding.end <= k.start or finding.start >= k.end for k in kept
        ):
            kept.append(finding)
    return sorted(kept, key=lambda f: f.start)
