"""A stand-in for the language model: no network, no cost, the same answer every time.

Tests and CI use it, and so does `--fake` on the command line. By default it "drafts" by quoting
one labelled line from each document it was given and citing that document, which is enough to
exercise everything around the model: the checks before sending, the record of the call, the
verification of citations. A test can hand it its own reply, or make it fail.

It says nothing about how well a real model writes.

言語モデルの代役: 通信なし、費用なし、毎回同じ答え。

テストと CI が使う。コマンドラインの `--fake` でも使う。既定では、渡された文書それぞれから、ラベルの付いた
行を1つ引用し、その文書を出典にして「下書き」する。モデルのまわりのもの（送る前の検査、呼び出しの記録、
出典の検証）をすべて動かすには、これで足りる。テストは、独自の答えを渡すことも、失敗させることもできる。

本物のモデルがどれだけうまく書くかについては、何も分からない。
"""

import re
from collections.abc import Callable

from pydantic import BaseModel

from riskcopilot.llm.client import Generated, Item, ToolCall, Turn

_DOCUMENT = re.compile(r'<document id="([^"]+)"[^>]*>\n(.*?)\n</document>', re.S)
Reply = Callable[[str, str, type[BaseModel]], BaseModel | None]


def quote_each_document(instructions: str, content: str, shape: type[BaseModel]) -> BaseModel:
    """The default reply: one claim per document, quoting its first "label: value" line.

    Example: a document "evidence:EV-1" with the line "Courier: Kestrel Couriers" gives the claim
    "The file states: Courier: Kestrel Couriers." with the source "evidence:EV-1".

    既定の答え: 文書ごとに主張を1つ。その文書の、最初の「ラベル: 値」の行を引用する。
    """
    claims = []
    for document_id, body in _DOCUMENT.findall(content):
        line = next((line.strip() for line in body.split("\n") if ": " in line), "")
        if line:
            claims.append({"text": f"The file states: {line}.", "sources": [document_id]})
    return shape.model_validate({"claims": claims[:8]})


class FakeLlm:
    """A model that answers from a function. It remembers what it was asked, for tests to inspect.

    関数で答えるモデル。何を尋ねられたかを覚えていて、テストが中を見られる。
    """

    def __init__(
        self,
        reply: Reply = quote_each_document,
        fail_with: Exception | None = None,
        steps: Callable[[list[Item], type[BaseModel]], BaseModel | list[ToolCall]] | None = None,
    ) -> None:
        """Choose how to answer: `reply` builds the answer; `fail_with` is raised in place of an answer.

        `steps` plays the model in a conversation with tools: given the conversation so far, it
        returns either the tool calls to make or the final answer.

        答え方を決める: `reply` が答えを作る。`fail_with` があれば、答える代わりにそれを例外として出す。
        `steps` は、道具つきの会話でモデルの役をする: ここまでの会話を受け取り、道具の呼び出しか、
        最終の答えを返す。
        """
        self.reply = reply
        self.fail_with = fail_with
        self.steps = steps
        self.asked: list[tuple[str, str]] = []
        self.conversations: list[list[Item]] = []
        self.tools_offered: list[list[str]] = []

    def generate(self, model: str, instructions: str, content: str, shape: type[BaseModel]) -> Generated:
        """Answer at once, counting four characters as one token. / すぐ答える。4文字を1トークンと数える。"""
        self.asked.append((instructions, content))
        if self.fail_with is not None:
            raise self.fail_with
        parsed = self.reply(instructions, content, shape)
        answer = parsed.model_dump_json() if parsed is not None else ""
        return Generated(parsed, (len(instructions) + len(content)) // 4, len(answer) // 4)

    def converse(
        self, model: str, instructions: str, items: list[Item], tools: list[dict], shape: type[BaseModel]
    ) -> Turn:
        """Take one step as `steps` says; without `steps`, answer with nothing to say.

        `steps` のとおりに1段階進める。`steps` がなければ、言うことのない答えを返す。
        """
        self.conversations.append(list(items))
        self.tools_offered.append([tool["name"] for tool in tools])
        if self.fail_with is not None:
            raise self.fail_with
        sent = sum(len(str(item)) for item in items) + len(instructions)
        move = (
            self.steps(items, shape) if self.steps is not None else shape.model_validate({"statements": []})
        )
        if isinstance(move, list):
            return Turn(None, tuple(move), sent // 4, 10)
        return Turn(move, (), sent // 4, len(move.model_dump_json()) // 4 if move is not None else 0)
