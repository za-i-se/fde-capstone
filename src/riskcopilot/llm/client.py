"""What the gateway needs from a model, and the OpenAI client that provides it.

This is the only module that imports the `openai` library. The gateway and everything above it
see the `LlmClient` protocol, so another provider is another class here and nothing else.

窓口がモデルに求めるものと、それを提供する OpenAI のクライアント。

`openai` のライブラリを import するのは、このモジュールだけ。窓口と、その上のすべては、`LlmClient` の
決まりだけを見る。別のプロバイダーにするには、ここにクラスを1つ足せば済む。
"""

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


class LlmClient(Protocol):
    """Anything that answers instructions and content with an object of a given shape.

    指示と内容に対して、決まった形のオブジェクトで答えるもの。
    """

    def generate(self, model: str, instructions: str, content: str, shape: type[BaseModel]) -> Generated:
        """Ask once. Raises on any failure. / 1回尋ねる。失敗したら例外を出す。"""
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
