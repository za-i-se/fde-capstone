"""Checking a draft's claims against the documents they cite. Code decides, not a model.

A claim is kept only if

    1. it cites at least one source,
    2. every source it cites is one of the documents that were handed to the model, and
    3. every checkable fact in its text (a token, an ID, a number with two or more digits) is
       written in at least one of the sources it cites.

So a claim that names an amount the cited document does not contain, or cites a document that
does not exist, never reaches the letter. What this cannot check is meaning: a sentence may
state a fact correctly and still draw a conclusion the document does not support. That is left
to the analyst who reviews the draft.

下書きの主張を、出典にした文書と突き合わせて確かめる。決めるのはコードで、モデルではない。

主張を残すのは、次のすべてを満たすときだけ:

    1. 出典を1つ以上挙げている。
    2. 挙げた出典が、どれも、モデルに渡した文書の1つである。
    3. 主張の中の、確かめられる事実（トークン、ID、2桁以上の数）が、どれも、挙げた出典のどれかに書かれている。

だから、出典の文書にない金額を挙げた主張や、存在しない文書を出典にした主張は、反論文に入らない。
ここで確かめられないのは、意味: 事実を正しく書きながら、文書が裏づけない結論を導く文はありうる。
そこは、下書きを確認するアナリストに残る。
"""

import re
from dataclasses import dataclass

_TOKEN = re.compile(r"\b[A-Z]{2,3}_[a-z2-7]{16}\b")
_IDENTIFIER = re.compile(r"\b[A-Z]{1,5}-?\d{3,}\b")
_NUMBER = re.compile(r"\d[\d,]*(?:\.\d+)?")

NO_SOURCE = "it cites no source"
UNKNOWN_SOURCE = "it cites a source that was not provided"
UNSUPPORTED = "it states a value that its sources do not contain"


@dataclass(frozen=True)
class CheckedClaim:
    """A claim of a draft with the outcome of the check. `reason` is empty for a claim that is kept.

    下書きの主張1つと、確かめた結果。残す主張では、`reason` は空。
    """

    text: str
    sources: tuple[str, ...]
    reason: str = ""
    unsupported: tuple[str, ...] = ()

    @property
    def kept(self) -> bool:
        """Whether the claim passed the check. / 主張が検査を通ったかどうか。"""
        return not self.reason


def facts_in(text: str) -> set[str]:
    """The checkable facts in a text: tokens, IDs and numbers of two or more digits.

    Numbers are compared without thousands separators and without zeros at the end of the decimals,
    so "17,900.01" and "17900.01" are the same, and so are "900.00" and "900".
    Example: "Order ORD-1950417 for 17,900.01 INR to NAM_jviwysfy2aosuff2"
    -> {"ORD-1950417", "17900.01", "NAM_jviwysfy2aosuff2"}.

    文章の中の、確かめられる事実: トークン、ID、2桁以上の数。

    数は、桁区切りと、小数の末尾の 0 を除いて比べる。"17,900.01" と "17900.01" は同じとみなす。
    "900.00" と "900" も同じとみなす。
    """
    facts = set(_TOKEN.findall(text)) | set(_IDENTIFIER.findall(text))
    rest = _IDENTIFIER.sub(" ", _TOKEN.sub(" ", text))
    for number in _NUMBER.findall(rest):
        plain = number.replace(",", "").rstrip(".")
        if "." in plain:
            plain = plain.rstrip("0").rstrip(".")
        if sum(character.isdigit() for character in plain) >= 2:
            facts.add(plain)
    return facts


def check(claims: list[tuple[str, list[str]]], sources: dict[str, str]) -> list[CheckedClaim]:
    """Check every claim against the sources it cites.

    In: the claims as (text, cited source IDs), and the documents that were handed to the model
    as {source ID: text}. Out: one `CheckedClaim` per claim, in the same order.

    すべての主張を、挙げた出典と突き合わせる。

    入力:（文、挙げた出典の ID）の形の主張と、モデルに渡した文書 {出典の ID: 文章}。
    出力: 主張1つにつき `CheckedClaim` を1つ。順番は同じ。
    """
    checked = []
    for text, cited in claims:
        cited = tuple(dict.fromkeys(cited))
        if not cited:
            checked.append(CheckedClaim(text, cited, NO_SOURCE))
            continue
        if any(source not in sources for source in cited):
            checked.append(CheckedClaim(text, cited, UNKNOWN_SOURCE))
            continue
        available = set().union(*(facts_in(f"{source}\n{sources[source]}") for source in cited))
        missing = tuple(sorted(facts_in(text) - available))
        checked.append(CheckedClaim(text, cited, UNSUPPORTED if missing else "", missing))
    return checked
