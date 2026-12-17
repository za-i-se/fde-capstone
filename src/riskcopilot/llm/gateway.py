"""The LLM gateway: every call to a language model passes through `LlmGateway.ask`.

    caller --> last check of the prompt --> model --> check of the answer --> caller
                      |                       |              |
                      +-----------------------+--------------+--> llm_calls (always one row)

What it does, in this order:

1. The last check before sending. The prompt is searched for the shapes of sensitive data (card
   numbers, contact details, secrets). The text was protected at ingestion; this is the net
   behind it. A hit means nothing is sent, a `leakage_blocked` security event is written, and
   the caller is told the model is unavailable.
2. The call, with the provider's own timeout and retries. A provider that failed several times
   in a row is not called for a while (`Breaker`): the caller gets the degraded answer at once
   instead of waiting for one more timeout.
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
2. 呼び出し。時間切れとやり直しは、プロバイダーのライブラリのものを使う。何回か続けて失敗した
   プロバイダーは、しばらく呼ばない（`Breaker`）: 呼ぶ側は、もう1回の時間切れを待たずに、
   すぐに劣化モードの答えを受け取る。
3. 答えにも、同じ検査をする。モデルがカード番号を作り出すことはありうる。そういう答えは捨てる。
4. 記録: モデル、目的、トークン数、秒数、結果。文章は決して残さない。

何が起きても、呼ぶ側に見えるのは1つの例外 `LlmUnavailable` だけで、呼ぶ側は劣化モードで答える。
採点はこのモジュールを呼ばないので、モデルの障害で取引が遅れることはない。

テストと評価のために、窓口は、やり取りの写しをメモリに持てる: 送ったものと、返ってきたもの、そのまま。
この出口の漏えいテストは、それで全文を読む。保存はしない。
"""

import json
import logging
import threading
import time
from dataclasses import dataclass

import psycopg
from pydantic import BaseModel

from riskcopilot import tracing
from riskcopilot.config import Settings
from riskcopilot.db.lent import LentConnection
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


class Breaker:
    """Stops calling a provider that keeps failing, so that people are not made to wait for it.

    After `threshold` failed calls in a row the breaker is open: for `pause` seconds every call
    is refused at once. After the pause one call is let through as a probe (the others are still
    refused); if it succeeds the breaker closes, if it fails the pause starts again.
    Example with threshold 3 and pause 30: three timeouts in a row, then for 30 seconds every
    caller gets the degraded answer immediately instead of waiting for a fourth timeout.

    Only failures of the provider count (no answer, an error). A refusal by the model or a
    blocked text says nothing about the provider's health.

    失敗が続く相手を呼ぶのをやめる。人を、その相手のために待たせないため。

    `threshold` 回続けて失敗すると、開く: `pause` 秒のあいだ、すべての呼び出しをすぐに断る。
    そのあと、1回だけ試しに通す（ほかは、まだ断る）。成功すれば閉じ、失敗すれば、また `pause` 秒待つ。
    例（threshold 3、pause 30）: タイムアウトが3回続いたら、30 秒のあいだ、誰が呼んでも、
    4回目のタイムアウトを待たずに、すぐに劣化モードの答えになる。

    数えるのは、相手の失敗だけ（答えがない、エラー）。モデルが断った、文章が止められた、は、
    相手の健康とは関係がない。
    """

    def __init__(self, threshold: int = 3, pause: float = 30.0, clock=time.monotonic) -> None:
        """Start closed. `clock` is replaceable for tests.

        閉じた状態で始める。`clock` はテストで差し替える。
        """
        self.threshold = threshold
        self.pause = pause
        self._clock = clock
        self._failures = 0
        self._refuse_until = 0.0
        self._lock = threading.Lock()

    def allow(self) -> bool:
        """May this call go to the provider? / この呼び出しを、相手に送ってよいか。"""
        with self._lock:
            now = self._clock()
            if now < self._refuse_until:
                return False
            if self._failures >= self.threshold:
                # The pause is over: this call is the probe; the others wait for its result.
                # 待ち時間が終わった: この呼び出しが試しの1回。ほかは、その結果を待つ。
                self._refuse_until = now + self.pause
            return True

    def succeeded(self) -> None:
        """The provider answered: close. / 相手が答えた: 閉じる。"""
        with self._lock:
            self._failures = 0
            self._refuse_until = 0.0

    def failed(self) -> None:
        """The provider did not answer: count, and open at the threshold.

        相手が答えなかった: 数え、しきい値で開く。
        """
        with self._lock:
            self._failures += 1
            if self._failures >= self.threshold:
                self._refuse_until = self._clock() + self.pause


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

    def __init__(
        self,
        client: LlmClient | None,
        model: str,
        keep_transcript: bool = False,
        breaker: Breaker | None = None,
        daily_limit: int | None = None,
    ) -> None:
        """Remember the client (None: no model is configured), the model, the breaker and the daily limit.

        `daily_limit` is how many calls a day may be answered by the model (None: no limit). An
        environment that other people can reach sets it, so that a shared key cannot be spent without end.

        クライアント（None なら、モデルの設定がない）、モデルの名前、ブレーカー、1日の上限を覚える。

        `daily_limit` は、モデルが1日に答えてよい呼び出しの数（None なら、上限なし）。ほかの人が届く環境で
        設定する。共有の鍵を、際限なく使われないようにするため。
        """
        self.client = client
        self.model = model
        self.breaker = breaker or Breaker()
        self.daily_limit = daily_limit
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
        self._check_breaker(connection, purpose, subject_ref)
        started = time.monotonic()
        try:
            generated = self.client.generate(self.model, instructions, content, shape)
        except Exception as error:
            seconds = time.monotonic() - started
            self.breaker.failed()
            self._record(
                connection, purpose, subject_ref, "failed", seconds=seconds, detail=type(error).__name__
            )
            logger.warning("language model call failed (%s) for %s", type(error).__name__, subject_ref)
            raise LlmUnavailable("The language model did not answer.") from None
        self.breaker.succeeded()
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
        self._check_breaker(connection, purpose, subject_ref)
        if isinstance(connection, LentConnection):
            # Nothing is read while the model thinks: let other requests use the connection.
            # モデルが考えるあいだは何も読まない: 接続を、ほかのリクエストに使わせる。
            connection.give_back()
        started = time.monotonic()
        try:
            turn = self.client.converse(self.model, instructions, items, tools, shape)
        except Exception as error:
            seconds = time.monotonic() - started
            self.breaker.failed()
            self._record(
                connection, purpose, subject_ref, "failed", seconds=seconds, detail=type(error).__name__
            )
            logger.warning("language model call failed (%s) for %s", type(error).__name__, subject_ref)
            raise LlmUnavailable("The language model did not answer.") from None
        self.breaker.succeeded()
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

    def _check_breaker(self, connection: psycopg.Connection, purpose: str, subject_ref: str) -> None:
        """Refuse the call at once while the breaker is open or today's limit is used up.

        The refusal is recorded like a failure, and the caller answers in degraded mode.

        ブレーカーが開いているあいだ、または今日の上限を使い切ったあとは、呼び出しをすぐに断る。

        断ったことは、失敗と同じように記録する。呼ぶ側は、劣化モードで答える。
        """
        if not self.breaker.allow():
            self._record(connection, purpose, subject_ref, "failed", detail="paused after repeated failures")
            raise LlmUnavailable(
                "The language model is not answering at the moment. It is tried again shortly."
            )
        if self.daily_limit is None:
            return
        # The limit counts the calls the model answered since midnight (UTC), whoever made them.
        # 上限は、真夜中（UTC）からモデルが答えた呼び出しを数える。誰の呼び出しかは問わない。
        answered = connection.execute(
            "SELECT count(*) FROM llm_calls WHERE outcome = 'ok' AND called_at >= date_trunc('day', now())"
        ).fetchone()[0]
        if answered >= self.daily_limit:
            self._record(connection, purpose, subject_ref, "failed", detail="daily limit reached")
            raise LlmUnavailable(
                "The language model has answered its limit of calls for today. Try again tomorrow."
            )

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
    client = OpenAIClient(
        settings.openai_api_key.get_secret_value(),
        settings.llm_timeout_seconds,
        settings.llm_max_output_tokens,
    )
    breaker = Breaker(settings.llm_breaker_failures, settings.llm_breaker_pause_seconds)
    return LlmGateway(client, settings.llm_model, keep_transcript, breaker, settings.llm_daily_call_limit)
