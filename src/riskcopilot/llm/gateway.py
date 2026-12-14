"""The LLM gateway: every call to a language model passes through `LlmGateway.ask`.

    caller --> last check of the prompt --> model --> check of the answer --> caller
                      |                       |              |
                      +-----------------------+--------------+--> llm_calls (always one row)

What it does, in this order:

1. The last check before sending. The prompt is searched for the shapes of sensitive data (card
   numbers, contact details, secrets). The text was protected at ingestion; this is the net
   behind it. A hit means nothing is sent, a `leakage_blocked` security event is written, and
   the caller is told the model is unavailable.
2. The call, with the provider's own timeout and retries.
3. The same check on the answer. A model can invent a card number; such an answer is thrown away.
4. The record: model, purpose, tokens, seconds, outcome. Never the text.

Whatever goes wrong, the caller sees one exception, `LlmUnavailable`, and answers in degraded
mode. Scoring never calls this module, so a model outage cannot delay a transaction.

For tests and evaluations the gateway can keep a transcript in memory: exactly what was sent and
what came back. It is how the leak test of this sink reads the full text. It is never stored.

LLM の窓口: 言語モデルへの呼び出しは、すべて `LlmGateway.ask` を通る。

行うこと（この順）:

1. 送る直前の、最後の検査。プロンプトから、機密のデータの形（カード番号、連絡先、シークレット）を探す。
   文章は取り込みのときに保護してある。これは、その後ろの網。見つかったら何も送らず、
   `leakage_blocked` のセキュリティイベントを残し、呼ぶ側には「モデルが使えない」と伝える。
2. 呼び出し。時間切れとやり直しは、プロバイダーのライブラリのものを使う。
3. 答えにも、同じ検査をする。モデルがカード番号を作り出すことはありうる。そういう答えは捨てる。
4. 記録: モデル、目的、トークン数、秒数、結果。文章は決して残さない。

何が起きても、呼ぶ側に見えるのは1つの例外 `LlmUnavailable` だけで、呼ぶ側は劣化モードで答える。
採点はこのモジュールを呼ばないので、モデルの障害で取引が遅れることはない。

テストと評価のために、窓口は、やり取りの写しをメモリに持てる: 送ったものと、返ってきたもの、そのまま。
この出口の漏えいテストは、それで全文を読む。保存はしない。
"""

import json
import logging
import time
from dataclasses import dataclass

import psycopg
from pydantic import BaseModel

from riskcopilot import tracing
from riskcopilot.config import Settings
from riskcopilot.llm.client import Item, LlmClient, OpenAIClient, Turn
from riskcopilot.llm.fake import FakeLlm
from riskcopilot.protection.text import remaining_shapes

logger = logging.getLogger(__name__)

FAKE_MODEL = "fake"


class LlmUnavailable(Exception):
    """The model could not be used for this call. `reason` is a sentence safe to show and to log.

    この呼び出しでは、モデルを使えなかった。`reason` は、見せても、ログに書いてもよい文。
    """

    def __init__(self, reason: str) -> None:
        """Keep the reason. / 理由を持つ。"""
        super().__init__(reason)
        self.reason = reason


@dataclass(frozen=True)
class Answer:
    """A checked answer of the model, and what the call cost.

    検査を通った、モデルの答えと、その呼び出しにかかったもの。
    """

    parsed: BaseModel
    model: str
    input_tokens: int
    output_tokens: int
    seconds: float


class LlmGateway:
    """The single door to a language model. Built once, used for every call.

    言語モデルへの、ただ1つの出入口。一度作って、すべての呼び出しで使う。
    """

    def __init__(self, client: LlmClient | None, model: str, keep_transcript: bool = False) -> None:
        """Remember the client (None: no model is configured) and the model name.

        クライアント（None なら、モデルの設定がない）と、モデルの名前を覚える。
        """
        self.client = client
        self.model = model
        self.transcript: list[dict] | None = [] if keep_transcript else None

    def ask(
        self,
        connection: psycopg.Connection,
        purpose: str,
        subject_ref: str,
        instructions: str,
        content: str,
        shape: type[BaseModel],
    ) -> Answer:
        """Ask the model once and return its checked answer, or raise `LlmUnavailable`.

        In: a connection (for the record and the security event; the caller commits), what the
        call is for, the ID of what it is about, the instructions, the content, and the shape the
        answer must have. Out: the answer as an object of that shape, with tokens and seconds.

        モデルに1回尋ね、検査を通った答えを返す。だめなら `LlmUnavailable` を出す。

        入力: 接続（記録とセキュリティイベントのため。確定は呼ぶ側）、呼び出しの目的、何についてかの ID、
        指示、内容、答えの形。出力: その形のオブジェクトにした答えと、トークン数、秒数。
        """
        shapes = remaining_shapes(instructions) + remaining_shapes(content)
        if shapes:
            self._blocked(connection, purpose, subject_ref, "prompt", shapes, "blocked_before_send")
        if self.client is None:
            self._record(connection, purpose, subject_ref, "failed", detail="no model configured")
            raise LlmUnavailable("No language model is configured.")
        started = time.monotonic()
        try:
            generated = self.client.generate(self.model, instructions, content, shape)
        except Exception as error:
            seconds = time.monotonic() - started
            self._record(
                connection, purpose, subject_ref, "failed", seconds=seconds, detail=type(error).__name__
            )
            logger.warning("language model call failed (%s) for %s", type(error).__name__, subject_ref)
            raise LlmUnavailable("The language model did not answer.") from None
        seconds = time.monotonic() - started
        tokens = {"input_tokens": generated.input_tokens, "output_tokens": generated.output_tokens}
        if generated.parsed is None:
            self._record(
                connection, purpose, subject_ref, "failed", seconds=seconds, detail="refused", **tokens
            )
            raise LlmUnavailable("The language model declined to answer.")
        answer = generated.parsed.model_dump_json()
        if self.transcript is not None:
            self.transcript.append(
                {
                    "purpose": purpose,
                    "subject": subject_ref,
                    "prompt": f"{instructions}\n{content}",
                    "answer": answer,
                }
            )
        shapes = remaining_shapes(answer)
        if shapes:
            self._blocked(
                connection, purpose, subject_ref, "answer", shapes, "blocked_response", seconds, tokens
            )
        self._record(connection, purpose, subject_ref, "ok", seconds=seconds, **tokens)
        return Answer(generated.parsed, self.model, generated.input_tokens, generated.output_tokens, seconds)

    def converse(
        self,
        connection: psycopg.Connection,
        purpose: str,
        subject_ref: str,
        instructions: str,
        items: list[Item],
        tools: list[dict],
        shape: type[BaseModel],
    ) -> Turn:
        """Take one step of a conversation with tools, with the same checks and record as `ask`.

        In: a connection (the caller commits), the purpose and subject, the instructions, the
        conversation so far (messages, earlier tool calls and their results), the tools on offer
        and the shape of the final answer. Out: a `Turn` with tool calls to run or the answer.
        Everything that is sent (messages, tool results, tool arguments) and everything that
        comes back (the answer, the arguments of new tool calls) passes the leakage check.
        Raises `LlmUnavailable` like `ask`.

        道具つきの会話を1段階進める。検査と記録は、`ask` と同じ。

        入力: 接続（確定は呼ぶ側）、目的と対象、指示、ここまでの会話（メッセージ、以前の道具の呼び出しと
        結果）、使える道具、最終の答えの形。出力: 実行する道具の呼び出しか、答えの入った `Turn`。
        送るもの（メッセージ、道具の結果、道具の引数）も、返ってきたもの（答え、新しい道具の呼び出しの引数）も、
        すべて漏えいの検査を通る。だめなときは、`ask` と同じく `LlmUnavailable` を出す。
        """
        outgoing = [instructions]
        for item in items:
            if "call" in item:
                outgoing.append(json.dumps(item["call"].arguments))
            else:
                outgoing.append(item.get("content") or item.get("output") or "")
        shapes = [shape_ for text in outgoing for shape_ in remaining_shapes(text)]
        if shapes:
            self._blocked(connection, purpose, subject_ref, "prompt", shapes, "blocked_before_send")
        if self.client is None:
            self._record(connection, purpose, subject_ref, "failed", detail="no model configured")
            raise LlmUnavailable("No language model is configured.")
        started = time.monotonic()
        try:
            turn = self.client.converse(self.model, instructions, items, tools, shape)
        except Exception as error:
            seconds = time.monotonic() - started
            self._record(
                connection, purpose, subject_ref, "failed", seconds=seconds, detail=type(error).__name__
            )
            logger.warning("language model call failed (%s) for %s", type(error).__name__, subject_ref)
            raise LlmUnavailable("The language model did not answer.") from None
        seconds = time.monotonic() - started
        tokens = {"input_tokens": turn.input_tokens, "output_tokens": turn.output_tokens}
        if not turn.calls and turn.parsed is None:
            self._record(
                connection, purpose, subject_ref, "failed", seconds=seconds, detail="refused", **tokens
            )
            raise LlmUnavailable("The language model declined to answer.")
        answer = (
            json.dumps([call.arguments for call in turn.calls])
            if turn.calls
            else turn.parsed.model_dump_json()
        )
        if self.transcript is not None:
            entry = {
                "purpose": purpose,
                "subject": subject_ref,
                "prompt": "\n".join(outgoing),
                "answer": answer,
            }
            self.transcript.append(entry)
        shapes = remaining_shapes(answer)
        if shapes:
            self._blocked(
                connection, purpose, subject_ref, "answer", shapes, "blocked_response", seconds, tokens
            )
        detail = "tools: " + ", ".join(call.name for call in turn.calls) if turn.calls else ""
        self._record(connection, purpose, subject_ref, "ok", seconds=seconds, detail=detail, **tokens)
        return turn

    def _blocked(
        self,
        connection: psycopg.Connection,
        purpose: str,
        subject_ref: str,
        where: str,
        shapes: list[str],
        outcome: str,
        seconds: float = 0.0,
        tokens: dict | None = None,
    ) -> None:
        """Record that a shape of sensitive data stopped the call, and raise. The value is not recorded.

        機密のデータの形が呼び出しを止めたことを記録し、例外を出す。値そのものは記録しない。
        """
        kinds = ", ".join(sorted(set(shapes)))
        connection.execute(
            "INSERT INTO security_events (kind, source, field_name, detail, record_ref) "
            "VALUES ('leakage_blocked', 'llm_gateway', %s, %s, %s)",
            (where, f"Shapes of sensitive data in the {where}: {kinds}. Purpose: {purpose}.", subject_ref),
        )
        self._record(
            connection, purpose, subject_ref, outcome, seconds=seconds, detail=kinds, **(tokens or {})
        )
        logger.warning("language model call blocked: %s in the %s for %s", kinds, where, subject_ref)
        raise LlmUnavailable(f"The call was stopped by the data protection check ({where}).")

    def _record(
        self,
        connection: psycopg.Connection,
        purpose: str,
        subject_ref: str,
        outcome: str,
        seconds: float = 0.0,
        detail: str = "",
        input_tokens: int = 0,
        output_tokens: int = 0,
    ) -> None:
        """Write the row of this call to `llm_calls`, and its span to the trace.

        The span carries what the row carries, except the detail text: purpose, model, outcome,
        tokens and seconds. Neither the prompt nor the answer is in it.

        この呼び出しの行を `llm_calls` に書き、スパンをトレースに書く。
        スパンに入れるのは、行と同じもの（詳細の文を除く）: 目的、モデル、結果、トークン数、秒数。
        プロンプトも答えも、入れない。
        """
        ended = time.time_ns()
        tracing.record(
            "llm.call", ended - int(seconds * 1e9), ended,
            llm__purpose=purpose, llm__model_name=self.model, llm__outcome=outcome,
            llm__seconds=round(seconds, 3),
            llm__token_count__prompt=input_tokens, llm__token_count__completion=output_tokens,
            openinference__span__kind="LLM",
        )  # fmt: skip
        connection.execute(
            "INSERT INTO llm_calls (purpose, subject_ref, model, outcome, input_tokens, output_tokens, "
            "seconds, detail) VALUES (%s, %s, %s, %s, %s, %s, %s, %s)",
            (
                purpose,
                subject_ref,
                self.model,
                outcome,
                input_tokens,
                output_tokens,
                round(seconds, 3),
                detail,
            ),
        )


def build_gateway(settings: Settings, fake: bool = False, keep_transcript: bool = False) -> LlmGateway:
    """The gateway that the settings describe.

    With `fake` it answers from the stand-in. With an API key it calls OpenAI. With neither it has
    no model, and every call ends in degraded mode.

    設定どおりの窓口。

    `fake` なら、代役が答える。API キーがあれば、OpenAI を呼ぶ。どちらもなければモデルがなく、
    すべての呼び出しが劣化モードで終わる。
    """
    if fake:
        return LlmGateway(FakeLlm(), FAKE_MODEL, keep_transcript)
    if settings.openai_api_key is None:
        return LlmGateway(None, settings.llm_model, keep_transcript)
    client = OpenAIClient(settings.openai_api_key.get_secret_value(), settings.llm_timeout_seconds)
    return LlmGateway(client, settings.llm_model, keep_transcript)
