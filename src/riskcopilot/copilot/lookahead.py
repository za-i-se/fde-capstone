"""The tools a question plainly needs, run by code before the model is asked.

The model's own first round only picks tools, and every round costs about 2.6 seconds of the
model's time: answers took two or three rounds, P95 9.6 seconds against the 8 of NFR-04. When a
question names a record (T-..., M-..., CB-..., DEV_...) or asks about deadlines or fraud rings, the
tool that answers it is obvious, so it is run first and its result is in the conversation when the
model is asked for the first time. A question that names nothing searches the knowledge base.

Only tools that read run here, as the person who asked, through the same checks as when the model
asks for them. A draft and the proposal of an action stay the model's decision.

質問が明らかに必要とする道具を、モデルに尋ねる前に、コードで実行する。

モデル自身の最初の往復は、道具を選ぶだけで、往復ごとにモデルの時間が約 2.6 秒かかる:
答えは2〜3往復かかり、P95 は 9.6 秒で、NFR-04 の 8 秒を超えていた。質問が記録を名指しするか
（T-...、M-...、CB-...、DEV_...）、期限や不正グループについて尋ねるときは、答える道具は明らかなので、
先に実行し、モデルに最初に尋ねる時点で、その結果が会話に入っているようにする。何も名指ししない
質問は、知識ベースを検索する。

ここで実行するのは、読むだけの道具だけで、尋ねた本人として、モデルが求めたときと同じ検査を通る。
下書きと操作の提案は、モデルの判断のままにする。
"""

import re

from riskcopilot.llm.client import ToolCall

TRANSACTION = re.compile(r"\bT-\d{4,}\b")
MERCHANT = re.compile(r"\bM-\d{3,}\b")
DISPUTE = re.compile(r"\bCB-\d{3,}\b")
DEVICE = re.compile(r"\bDEV_[A-Za-z0-9]+\b")
DEADLINES = re.compile(r"deadline|overdue|\bdue\b|\bwill miss\b|期限|締め切り|期日", re.IGNORECASE)
RINGS = re.compile(r"\brings?\b|不正グループ|リング", re.IGNORECASE)
MOST = 4


def likely_calls(message: str, subject: str = "") -> list[ToolCall]:
    """The read-only tool calls that the question and its subject plainly need, at most four.

    Example: "Why did merchant M-20431's refund rate triple?" -> merchant_profile(M-20431);
    "Which disputes will miss their deadline?" -> deadlines_at_risk(); "What evidence is needed
    for goods not received?" -> search_knowledge(the question).

    質問と、その会話の対象が明らかに必要とする、読むだけの道具の呼び出し（4つまで）。

    例: "Why did merchant M-20431's refund rate triple?" -> merchant_profile(M-20431)、
    "Which disputes will miss their deadline?" -> deadlines_at_risk()、"What evidence is needed
    for goods not received?" -> search_knowledge(質問そのもの)。
    """
    text = f"{subject} {message}"
    calls: list[tuple[str, dict]] = []
    calls += [("dispute_status", {"dispute_id": found}) for found in _unique(DISPUTE, text)]
    calls += [("merchant_profile", {"merchant_id": found}) for found in _unique(MERCHANT, text)]
    calls += [("lookup_transaction", {"txn_id": found}) for found in _unique(TRANSACTION, text)]
    calls += [("device_history", {"device_token": found}) for found in _unique(DEVICE, text)]
    if DEADLINES.search(message):
        calls.append(("deadlines_at_risk", {}))
    if RINGS.search(message):
        merchants = _unique(MERCHANT, text)
        calls.append(("find_rings", {"merchant_id": merchants[0] if len(merchants) == 1 else None}))
    if not calls:
        calls.append(("search_knowledge", _search(message)))
    chosen = enumerate(calls[:MOST], start=1)
    return [ToolCall(f"ahead_{number}", name, arguments) for number, (name, arguments) in chosen]


def _unique(pattern: re.Pattern, text: str) -> list[str]:
    """The matches of a pattern in the order they first appear, each once.

    パターンに合う部分を、最初に現れた順に、1回ずつ。
    """
    return list(dict.fromkeys(pattern.findall(text)))


def _search(question: str) -> dict:
    """The arguments of an unfiltered knowledge search for the question as asked.

    質問そのままで、絞り込みなしに知識ベースを検索する引数。
    """
    filters = ("kind", "merchant_id", "reason_code", "payment_method", "received_from", "received_to")
    return {"question": question, **dict.fromkeys(filters)}
