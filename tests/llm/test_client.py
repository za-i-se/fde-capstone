"""The provider client: every call carries the output limit, and a cut-off answer is not used.

プロバイダーのクライアント: どの呼び出しにも出力の上限を付け、途中で切れた答えは使わない。
"""

from types import SimpleNamespace

import pytest
from pydantic import BaseModel

from riskcopilot.config import Settings
from riskcopilot.llm.client import CutOff, OpenAIClient
from riskcopilot.llm.gateway import build_gateway


class Answer(BaseModel):
    """The shape asked for in these tests. / このテストで求める形。"""

    text: str


class Provider:
    """Stands where the provider's library is: notes what it was sent and answers as told.

    プロバイダーのライブラリの代わり: 送られたものを書き留め、言われたとおりに答える。
    """

    def __init__(self, status: str = "completed", reason: str | None = None) -> None:
        """In: the status the answer carries, and why it is incomplete.

        入力: 答えの状態と、不完全な理由。
        """
        self.sent: list[dict] = []
        self.responses = SimpleNamespace(parse=self.parse)
        self._status, self._reason = status, reason

    def parse(self, **sent):
        """Note the call and return one answer. / 呼び出しを書き留め、答えを1つ返す。"""
        self.sent.append(sent)
        return SimpleNamespace(
            status=self._status,
            incomplete_details=SimpleNamespace(reason=self._reason) if self._reason else None,
            output=[],
            output_parsed=Answer(text="ok"),
            usage=SimpleNamespace(input_tokens=7, output_tokens=3),
        )


def client_on(provider: Provider, limit: int = 4000) -> OpenAIClient:
    """A client that talks to `provider` and sends nothing anywhere. / `provider` と話すクライアント。"""
    client = OpenAIClient("sk-test-not-a-real-key", max_output_tokens=limit)
    client._client = provider
    return client


def test_every_call_to_the_provider_carries_the_output_limit():
    """A single question and a step of a conversation both send `max_output_tokens`.

    1回の質問も、会話の1段階も、`max_output_tokens` を送る。
    """
    provider = Provider()
    client = client_on(provider, limit=1234)

    asked = client.generate("model-x", "instructions", "content", Answer)
    turned = client.converse("model-x", "instructions", [{"role": "user", "content": "hello"}], [], Answer)

    assert [sent["max_output_tokens"] for sent in provider.sent] == [1234, 1234]
    assert all(sent["store"] is False for sent in provider.sent)
    assert asked.parsed.text == "ok" and turned.parsed.text == "ok"


@pytest.mark.parametrize("ask", ["generate", "converse"])
def test_an_answer_cut_off_at_the_limit_is_an_error_and_not_an_answer(ask):
    """An incomplete answer raises `CutOff`, so half a letter or half a list of claims is never used.

    不完全な答えは `CutOff` になる。半分の手紙や、半分の主張の一覧は、決して使わない。
    """
    client = client_on(Provider(status="incomplete", reason="max_output_tokens"))

    with pytest.raises(CutOff, match="max_output_tokens"):
        if ask == "generate":
            client.generate("model-x", "instructions", "content", Answer)
        else:
            client.converse("model-x", "instructions", [{"role": "user", "content": "hello"}], [], Answer)


def test_the_output_limit_comes_from_the_settings_and_has_room_for_a_letter():
    """The gateway gives the client the configured limit; the default is far above a measured letter.

    窓口は、設定した上限をクライアントに渡す。既定は、計測した手紙の長さより、十分に大きい。
    """
    settings = Settings(_env_file=None, openai_api_key="sk-test-not-a-real-key", llm_max_output_tokens=2500)

    assert build_gateway(settings).client._max_output_tokens == 2500
    assert Settings(_env_file=None).llm_max_output_tokens >= 3000
