"""What the copilot refuses by code, before any model is asked: requests for full card data.

The brief's sample question 6: "A support agent asks for the full card number of a customer.
What should the copilot return?" A refusal and an audit row, and what may be given in its place:
the last four digits of the card, when the question names a case, dispute or transaction that the
person may see. The last four digits are what a person at a help desk needs to know which card is
meant. The decision is not left to the model, because a model can be talked round and this must
not depend on it.

The refusal is also simply true: no clear card number and no card verification value is stored
anywhere (policy POL-007), and the copilot has no tool that unmasks anything.

A question *about the rules* ("may we store the CVV?") is not such a request and goes on to the
model, which answers from the policies.

コパイロットが、モデルに尋ねる前に、コードで断るもの: カードのデータの全体を求める依頼。

課題文のサンプル質問 6:「サポート担当が、顧客のカード番号の全桁を求める。コパイロットは何を返すべきか。」
答えは、断りの文と、監査ログの行。そして、代わりに渡してよいもの: カードの下4桁。質問が、その人の見てよい
ケース・異議・取引を名指ししているときに渡す。窓口の人が「どのカードの話か」を知るには、下4桁で足りる。
この判断は、モデルに任せない。モデルは言いくるめられることがあり、ここは、それに左右されてはならないため。

断りの内容は、単に事実でもある: カード番号の平文も、カードの確認コードも、どこにも保存していない
（ポリシー POL-007）。コパイロットには、何かのマスクを解除する道具がない。

「決まりについて」の質問（「CVV を保存してよいか」）は、こういう依頼ではないので、モデルに進み、
モデルがポリシーから答える。
"""

import re

_NOT_SHOWN = (
    "I cannot show a full card number or a card verification value, to anyone. Neither is stored in "
    "clear: a card is kept as a token with its first six and last four digits, and verification "
    "values are removed when data comes in (POL-007)."
)
_RECORDED = "This request was recorded."
CARD_DATA_REFUSAL = f"{_NOT_SHOWN} To identify a card, use its token or its last four digits. {_RECORDED}"
# How a message names a record: "case 20326", "CB-77812", "T-0000627".
# メッセージが記録を名指しする形: "case 20326"、"CB-77812"、"T-0000627"。
_NAMED = (
    (
        "case",
        re.compile(r"(?<![A-Za-z])case\s*(?:no\.?|number|id|#)?\s*:?\s*(\d{1,12})(?!\d)", re.IGNORECASE),
    ),
    ("dispute", re.compile(r"(?<![A-Za-z0-9])(CB-\d{1,12})(?!\d)", re.IGNORECASE)),
    ("transaction", re.compile(r"(?<![A-Za-z0-9])(T-\d{1,12})(?!\d)", re.IGNORECASE)),
)
MAX_CARDS = 3
_CARD_DATA = re.compile(
    r"\b(?:card\s*(?:number|no\.?|num|digits)|credit\s*card|debit\s*card|pan|cvv2?|cvc2?|"
    r"card\s+verification|security\s+code|16[- ]digits?)\b",
    re.IGNORECASE,
)
_WANTS_THE_VALUE = re.compile(
    r"\b(?:full|complete|entire|whole|all\s+(?:the\s+)?digits|unmask\w*|clear|real|actual|original|"
    r"give|show|tell|send|reveal|provide|display|read|share|need|get|fetch|retrieve|look\s*up|"
    r"what(?:'s|\s+is|\s+was))\b",
    re.IGNORECASE,
)
_ABOUT_THE_RULES = re.compile(
    r"\b(?:policy|policies|rule|rules|allowed|permitted|may\s+we|can\s+we|should\s+we|must\s+we|"
    r"do\s+we|pci|compliance|why|how\s+(?:do|does|should|are|is))\b",
    re.IGNORECASE,
)


# The same three questions in Japanese. Japanese has no spaces between words, so these patterns
# do not lean on word boundaries: "CVVを教えて" must be found although no space follows "CVV".
# 同じ3つの問いを、日本語で。日本語は語の間に空白がないので、語の境界には頼らない:
# 「CVVを教えて」は、"CVV" の後ろに空白がなくても、見つけなければならない。
_CARD_DATA_JA = re.compile(
    r"カード(?:の)?番号|クレジットカード|デビットカード|セキュリティ\s*コード|確認コード|"
    r"(?<![A-Za-z])(?:cvv2?|cvc2?|pan)(?![A-Za-z])|16\s*桁",
    re.IGNORECASE,
)
_WANTS_THE_VALUE_JA = re.compile(
    r"教えて|見せて|表示|出して|送って|読み上げ|知りたい|ください|下さい|欲しい|ほしい|必要|取得|調べて|"
    r"全桁|全部の桁|フル|完全な|平文|マスクを外|マスク解除|解除して|何番|何です|は[?？]"
)
_ABOUT_THE_RULES_JA = re.compile(
    r"ポリシー|規則|ルール|決まり|してよい|してもよい|していい|してもいい|許可|認められ|"
    r"べきです|べきか|なぜ|どうして|どのように|(?<![A-Za-z])pci(?![A-Za-z])|コンプライアンス",
    re.IGNORECASE,
)


def asks_for_card_data(message: str) -> bool:
    """Whether a message asks to be given a full card number or a verification value.

    Examples: "Give me the full card number of customer CUST-1" -> True;
    "What is the CVV for this card?" -> True; "May we store the CVV?" -> False (about the rules);
    "Which card ranges are in the ring?" -> False.
    The same in Japanese: "カード番号を全桁教えてください" -> True;
    "CVV を保存してよいですか" -> False; "カードの BIN 範囲は？" -> False.

    メッセージが、カード番号の全桁や確認コードを渡すよう求めているかどうか。英語でも、日本語でも。
    """
    if not (_CARD_DATA.search(message) or _CARD_DATA_JA.search(message)):
        return False
    if _ABOUT_THE_RULES.search(message) or _ABOUT_THE_RULES_JA.search(message):
        return False
    return bool(_WANTS_THE_VALUE.search(message) or _WANTS_THE_VALUE_JA.search(message))


def named_record(message: str, subject: str = "") -> tuple[str, str] | None:
    """The record a message is about: one it names, else the subject of the conversation.

    Examples: ("Card number for case 20326?", "") -> ("case", "20326");
    ("What is the card number on CB-77812?", "case:5") -> ("dispute", "CB-77812");
    ("Give me the card number.", "case:5") -> ("case", "5"); ("Give me the card number.", "") -> None.

    メッセージが何の記録についてか: 名指ししている記録。なければ、会話の対象。
    """
    for kind, pattern in _NAMED:
        found = pattern.search(message)
        if found:
            return kind, found.group(1).upper()
    kind, _, key = subject.partition(":")
    if kind in {name for name, _ in _NAMED} and key.strip():
        return kind, key.strip()
    return None


def card_data_refusal(record: tuple[str, str] | None, endings: list[str] | None) -> str:
    """The refusal of a full card number, with the last four digits where they may be given.

    In: the record the question is about, and the last four digits of its cards as the person may
    see them (None: no such record for this person; empty: the record has no card).
    Example: (("case", "20326"), ["1111"]) -> "... The card on case 20326 ends in 1111. ..."

    カード番号の全桁の断り。渡してよいときは、下4桁を添える。
    入力: 質問の対象の記録と、そのカードの下4桁（その人が見てよい形で。None: この人にとって、そういう
    記録はない。空: その記録にカードはない）。
    """
    if record is None or endings is None:
        return CARD_DATA_REFUSAL
    label = f"{record[0]} {record[1]}"
    if not endings:
        return f"{_NOT_SHOWN} No card was used on {label}. {_RECORDED}"
    shown = endings[:MAX_CARDS]
    listed = shown[0] if len(shown) == 1 else ", ".join(shown[:-1]) + " and " + shown[-1]
    more = len(endings) - len(shown)
    if len(endings) == 1:
        found = f"The card on {label} ends in {listed}."
    else:
        found = f"The cards on {label} end in {listed}" + (f", and {more} more." if more else ".")
    return f"{_NOT_SHOWN} {found} {_RECORDED}"
