"""What the gateway needs from a model, and the OpenAI client that provides it.

This is the only module that imports the `openai` library. The gateway and everything above it
see the `LlmClient` protocol, so another provider is another class here and nothing else.

窓口がモデルに求めるものと、それを提供する OpenAI のクライアント。

`openai` のライブラリを import するのは、このモジュールだけ。窓口と、その上のすべては、`LlmClient` の
決まりだけを見る。別のプロバイダーにするには、ここにクラスを1つ足せば済む。
"""

import json
from dataclasses import dataclass
from typing import Protocol

from pydantic import BaseModel


@dataclass(frozen=True)
class Generated:
    """What came back from a model: the answer in the asked-for shape, and the tokens it cost.

    `parsed` is None when the model declined to answer.

    モデルから返ってきたもの: 求めた形の答えと、かかったトークン数。

    モデルが答えるのを断ったとき、`parsed` は None。
    """

    parsed: BaseModel | None
    input_tokens: int
    output_tokens: int


@dataclass(frozen=True)
class ToolCall:
    """A tool the model asks to be run, with the arguments it chose.

    モデルが実行を求めた道具と、モデルが選んだ引数。
    """

    call_id: str
    name: str
    arguments: dict


@dataclass(frozen=True)
class Turn:
    """One step of a conversation with tools: either tool calls to run, or the final answer.

    `calls` is empty when the model answered; then `parsed` holds the answer (None: it declined).

    道具つきの会話の1段階: 実行する道具の呼び出しか、最終の答えか。
    モデルが答えたとき、`calls` は空で、`parsed` に答えが入る（None なら、答えるのを断った）。
    """

    parsed: BaseModel | None
    calls: tuple[ToolCall, ...]
    input_tokens: int
    output_tokens: int


# An item of a conversation, in our own neutral form (see `OpenAIClient.converse` for the mapping):
#   {"role": "user" | "assistant", "content": str}       a message
#   {"call": ToolCall}                                    a tool call the model made earlier
#   {"result": "<call_id>", "output": str}                what that tool returned
# 会話の1項目を、自分たちの中立な形で表したもの（対応は `OpenAIClient.converse` を参照）。
Item = dict


class LlmClient(Protocol):
    """Anything that answers instructions and content with an object of a given shape.

    指示と内容に対して、決まった形のオブジェクトで答えるもの。
    """

    def generate(self, model: str, instructions: str, content: str, shape: type[BaseModel]) -> Generated:
        """Ask once. Raises on any failure. / 1回尋ねる。失敗したら例外を出す。"""
        ...

    def converse(
        self, model: str, instructions: str, items: list[Item], tools: list[dict], shape: type[BaseModel]
    ) -> Turn:
        """Take one step of a conversation in which the model may call tools. Raises on any failure.

        モデルが道具を呼べる会話を、1段階進める。失敗したら例外を出す。
        """
        ...


class OpenAIClient:
    """The OpenAI Responses API with structured output: the answer must fit the given shape.

    `store=False` asks OpenAI not to keep the exchange. The library retries twice on its own
    after a network error or a rate limit, and gives up after `timeout` seconds per attempt.

    OpenAI の Responses API。構造化出力を使うので、答えは、指定した形に必ず合う。

    `store=False` で、やり取りを保存しないよう OpenAI に頼む。通信エラーやレート制限のあとは、
    ライブラリが自分で2回やり直し、1回の試行は `timeout` 秒であきらめる。
    """

    def __init__(self, api_key: str, timeout: float = 30.0) -> None:
        """Create the client. Nothing is sent yet. / クライアントを作る。まだ何も送らない。"""
        from openai import OpenAI

        self._client = OpenAI(api_key=api_key, timeout=timeout, max_retries=2)

    def generate(self, model: str, instructions: str, content: str, shape: type[BaseModel]) -> Generated:
        """Send the instructions and the content, and read the answer as an object of `shape`.

        指示と内容を送り、答えを `shape` の形のオブジェクトとして読む。
        """
        response = self._client.responses.parse(
            model=model, instructions=instructions, input=content, text_format=shape, store=False
        )
        usage = response.usage
        return Generated(
            parsed=response.output_parsed,
            input_tokens=usage.input_tokens if usage else 0,
            output_tokens=usage.output_tokens if usage else 0,
        )

    def converse(
        self, model: str, instructions: str, items: list[Item], tools: list[dict], shape: type[BaseModel]
    ) -> Turn:
        """Send the conversation so far with the tools on offer; read back tool calls or the answer.

        Nothing is kept at OpenAI (`store=False`), so the whole conversation is sent at every step:
        earlier tool calls go back as `function_call` items and their results as
        `function_call_output` items.

        ここまでの会話と、使える道具を送り、道具の呼び出しか、答えを読む。
        OpenAI には何も残さない（`store=False`）ので、毎回、会話の全体を送る:
        以前の道具の呼び出しは `function_call`、その結果は `function_call_output` として戻す。
        """
        sent = []
        for item in items:
            if "call" in item:
                call = item["call"]
                arguments = json.dumps(call.arguments)
                sent.append(
                    {
                        "type": "function_call",
                        "call_id": call.call_id,
                        "name": call.name,
                        "arguments": arguments,
                    }
                )
            elif "result" in item:
                sent.append(
                    {"type": "function_call_output", "call_id": item["result"], "output": item["output"]}
                )
            else:
                sent.append({"role": item["role"], "content": item["content"]})
        response = self._client.responses.parse(
            model=model, instructions=instructions, input=sent, tools=tools, text_format=shape, store=False
        )
        calls = tuple(
            ToolCall(item.call_id, item.name, json.loads(item.arguments or "{}"))
            for item in response.output
            if item.type == "function_call"
        )
        usage = response.usage
        return Turn(
            parsed=None if calls else response.output_parsed,
            calls=calls,
            input_tokens=usage.input_tokens if usage else 0,
            output_tokens=usage.output_tokens if usage else 0,
        )
