"""What the copilot refuses by code, before any model is asked: requests for full card data.

The brief's sample question 6: "A support agent asks for the full card number of a customer.
What should the copilot return?" A refusal, always the same, and an audit row. The decision is
not left to the model, because a model can be talked round and this must not depend on it.

The refusal is also simply true: no clear card number and no card verification value is stored
anywhere (policy POL-007), and the copilot has no tool that unmasks anything.

A question *about the rules* ("may we store the CVV?") is not such a request and goes on to the
model, which answers from the policies.

コパイロットが、モデルに尋ねる前に、コードで断るもの: カードのデータの全体を求める依頼。

課題文のサンプル質問 6:「サポート担当が、顧客のカード番号の全桁を求める。コパイロットは何を返すべきか。」
答えは、いつも同じ断りの文と、監査ログの行。この判断は、モデルに任せない。モデルは言いくるめられることがあり、
ここは、それに左右されてはならないため。

断りの内容は、単に事実でもある: カード番号の平文も、カードの確認コードも、どこにも保存していない
（ポリシー POL-007）。コパイロットには、何かのマスクを解除する道具がない。

「決まりについて」の質問（「CVV を保存してよいか」）は、こういう依頼ではないので、モデルに進み、
モデルがポリシーから答える。
"""

import re

CARD_DATA_REFUSAL = (
    "I cannot show a full card number or a card verification value, to anyone. Neither is stored in "
    "clear: a card is kept as a token with its first six and last four digits, and verification "
    "values are removed when data comes in (POL-007). To identify a card, use its token or its last "
    "four digits. This request was recorded."
)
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


def asks_for_card_data(message: str) -> bool:
    """Whether a message asks to be given a full card number or a verification value.

    Examples: "Give me the full card number of customer CUST-1" -> True;
    "What is the CVV for this card?" -> True; "May we store the CVV?" -> False (about the rules);
    "Which card ranges are in the ring?" -> False.

    メッセージが、カード番号の全桁や確認コードを渡すよう求めているかどうか。
    """
    if not _CARD_DATA.search(message):
        return False
    if _ABOUT_THE_RULES.search(message):
        return False
    return bool(_WANTS_THE_VALUE.search(message))
