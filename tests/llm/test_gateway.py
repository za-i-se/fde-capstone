"""The LLM gateway: the checks around a call, the record of it, and one kind of failure for callers.

LLM の窓口のテスト: 呼び出しの前後の検査、その記録、そして、呼ぶ側に見える失敗が1種類であること。
"""

import subprocess
import sys

import pytest
from pydantic import BaseModel

from riskcopilot.config import Settings
from riskcopilot.llm.fake import FakeLlm
from riskcopilot.llm.gateway import FAKE_MODEL, Breaker, LlmGateway, LlmUnavailable, build_gateway


class Note(BaseModel):
    """The shape asked of the model in these tests. / このテストでモデルに求める形。"""

    text: str


@pytest.fixture
def db(connection, app_connection):
    """A connection as the application role on empty tables; what a test writes is rolled back.

    空の表に対する、アプリ用の役割の接続。テストが書いたものは、取り消す。
    """
    yield app_connection
    app_connection.rollback()


def say(text):
    """A reply function that always answers with the given text. / いつも決まった文で答える関数。"""
    return lambda instructions, content, shape: shape(text=text)


def calls(connection):
    """The rows of `llm_calls` written on this connection. / この接続で書いた `llm_calls` の行。"""
    return connection.execute(
        "SELECT purpose, subject_ref, model, outcome, input_tokens, output_tokens, detail FROM llm_calls "
        "ORDER BY call_id"
    ).fetchall()


def events(connection):
    """The security events of the gateway on this connection. / この接続での、窓口のセキュリティイベント。"""
    return connection.execute(
        "SELECT kind, field_name, detail, record_ref FROM security_events WHERE source = 'llm_gateway'"
    ).fetchall()


def test_answer_comes_back_parsed_and_the_call_is_recorded(db):
    """A normal call returns an object of the asked shape and leaves one row with tokens and outcome.

    ふつうの呼び出しは、求めた形のオブジェクトを返し、トークン数と結果の入った行を1つ残す。
    """
    fake = FakeLlm(say("The order was delivered."))
    gateway = LlmGateway(fake, "model-x")

    answer = gateway.ask(db, "test", "CB-1", "Summarise.", "Order ORD-1950417 shipped.", Note)

    assert answer.parsed == Note(text="The order was delivered.")
    assert (answer.model, answer.input_tokens > 0, answer.output_tokens > 0) == ("model-x", True, True)
    assert [(row[0], row[1], row[2], row[3]) for row in calls(db)] == [("test", "CB-1", "model-x", "ok")]
    assert fake.asked == [("Summarise.", "Order ORD-1950417 shipped.")]
    assert gateway.transcript is None


def test_prompt_with_a_clear_card_number_is_never_sent(db):
    """The last check stops the call, records a security event without the value, and sends nothing.

    最後の検査が呼び出しを止め、値を含まないセキュリティイベントを残し、何も送らない。
    """
    fake = FakeLlm(say("ok"))
    gateway = LlmGateway(fake, "model-x")

    with pytest.raises(LlmUnavailable) as stopped:
        gateway.ask(
            db,
            "test",
            "CB-1",
            "Summarise.",
            "Card 4111 1111 1111 1111, mail a@mail.example",
            Note,
        )

    assert fake.asked == []
    assert "data protection check" in stopped.value.reason
    assert [row[3] for row in calls(db)] == ["blocked_before_send"]
    ((kind, where, detail, ref),) = events(db)
    assert (kind, where, ref) == ("leakage_blocked", "prompt", "CB-1")
    assert "pan" in detail and "email" in detail
    assert "4111" not in detail and "mail.example" not in detail


def test_answer_with_a_card_number_is_thrown_away(db):
    """A model can invent sensitive-looking values; such an answer does not reach the caller.

    モデルは、機密らしい値を作り出すことがある。そういう答えは、呼ぶ側に届かない。
    """
    gateway = LlmGateway(FakeLlm(say("Refund to card 4111 1111 1111 1111.")), "model-x")

    with pytest.raises(LlmUnavailable):
        gateway.ask(db, "test", "CB-1", "Summarise.", "Order shipped.", Note)

    assert [row[3] for row in calls(db)] == ["blocked_response"]
    assert [(row[0], row[1]) for row in events(db)] == [("leakage_blocked", "answer")]


def test_every_failure_of_the_model_is_one_exception_for_the_caller(db):
    """A timeout, a refusal and a missing model all end as `LlmUnavailable`, each with its record.

    時間切れ、拒否、モデルの設定なしは、どれも `LlmUnavailable` で終わり、それぞれ記録が残る。
    """
    timed_out = LlmGateway(FakeLlm(fail_with=TimeoutError("secret detail sk_live_abcdefghijklmnop1234")), "m")
    refused = LlmGateway(FakeLlm(lambda instructions, content, shape: None), "m")
    missing = LlmGateway(None, "m")

    reasons = []
    for gateway in (timed_out, refused, missing):
        with pytest.raises(LlmUnavailable) as failure:
            gateway.ask(db, "test", "CB-1", "Summarise.", "Order shipped.", Note)
        reasons.append(failure.value.reason)

    assert [(row[3], row[6]) for row in calls(db)] == [
        ("failed", "TimeoutError"), ("failed", "refused"), ("failed", "no model configured"),
    ]  # fmt: skip
    assert not any("sk_live" in reason for reason in reasons)
    assert failure.value.__cause__ is None


def test_a_provider_that_keeps_failing_is_not_called_until_the_pause_is_over(db):
    """After three failures in a row the model is not called; after the pause one call probes it.

    While the breaker is open the caller is refused at once, without a call to the provider, and
    the refusal is recorded. The probe after the pause decides: a failure starts the pause again,
    an answer closes the breaker.

    3回続けて失敗したら、モデルを呼ばない。待ち時間のあと、1回だけ試す。
    開いているあいだ、呼ぶ側は、プロバイダーを呼ばずに、すぐに断られる。断ったことは記録に残る。
    待ち時間のあとの試しの1回が決める: 失敗なら待ち時間をやり直し、答えが返れば閉じる。
    """
    now = [0.0]
    fake = FakeLlm(say("fine"), fail_with=TimeoutError("down"))
    gateway = LlmGateway(fake, "m", breaker=Breaker(threshold=3, pause=30.0, clock=lambda: now[0]))

    def ask():
        """One call; out: the answer's text or the reason it failed.

        呼び出し1回。答えの文か、失敗の理由。
        """
        try:
            return gateway.ask(db, "test", "CB-1", "Summarise.", "Order shipped.", Note).parsed.text
        except LlmUnavailable as failure:
            return failure.reason

    first_three = [ask() for _ in range(3)]
    while_open = [ask() for _ in range(5)]
    sent_during_the_outage = len(fake.asked)
    now[0] = 31.0
    failed_probe = ask()
    refused_after_the_probe = ask()
    now[0] = 62.0
    fake.fail_with = None
    recovered = [ask(), ask()]

    assert first_three == ["The language model did not answer."] * 3
    assert all("not answering at the moment" in reason for reason in while_open)
    assert sent_during_the_outage == 3
    assert failed_probe == "The language model did not answer."
    assert "not answering at the moment" in refused_after_the_probe
    assert recovered == ["fine", "fine"]
    assert len(fake.asked) == 6
    details = [row[6] for row in calls(db)]
    assert details.count("paused after repeated failures") == 6 and details.count("TimeoutError") == 4


def test_a_refusal_or_a_blocked_text_does_not_open_the_breaker(db):
    """Only a failure of the provider counts: refusals and blocked prompts leave the model in use.

    数えるのは、プロバイダーの失敗だけ: モデルが断っても、プロンプトが止められても、モデルは使い続ける。
    """
    fake = FakeLlm(lambda instructions, content, shape: None)
    gateway = LlmGateway(fake, "m", breaker=Breaker(threshold=2, pause=30.0))

    for _ in range(4):
        with pytest.raises(LlmUnavailable):
            gateway.ask(db, "test", "CB-1", "Summarise.", "Order shipped.", Note)
    for _ in range(3):
        with pytest.raises(LlmUnavailable):
            gateway.ask(db, "test", "CB-1", "Summarise.", "Card 4111 1111 1111 1111.", Note)
    fake.reply = say("fine")

    assert gateway.ask(db, "test", "CB-1", "Summarise.", "Order shipped.", Note).parsed.text == "fine"
    assert len(fake.asked) == 5


def test_daily_limit_stops_further_calls_and_the_refusal_is_recorded(db):
    """Two calls a day are allowed: the third is not sent to the model, says why, and leaves a row.

    1日に 2 回まで: 3 回目はモデルに送られず、理由を言い、行を残す。
    """
    fake = FakeLlm(say("fine"))
    gateway = LlmGateway(fake, "m", daily_limit=2)

    for _ in range(2):
        assert gateway.ask(db, "test", "CB-1", "Summarise.", "Order shipped.", Note).parsed.text == "fine"
    with pytest.raises(LlmUnavailable, match="limit of calls for today"):
        gateway.ask(db, "test", "CB-1", "Summarise.", "Order shipped.", Note)
    last = db.execute("SELECT outcome, detail FROM llm_calls ORDER BY call_id DESC LIMIT 1").fetchone()

    assert len(fake.asked) == 2 and last == ("failed", "daily limit reached")
    assert LlmGateway(fake, "m").daily_limit is None


def test_record_of_a_call_never_holds_the_text(db):
    """`llm_calls` has no column for a prompt or an answer, and the words of neither appear in a row.

    `llm_calls` には、プロンプトや答えを入れる列がない。どちらの言葉も、行には現れない。
    """
    gateway = LlmGateway(FakeLlm(say("zebra-answer")), "model-x")
    gateway.ask(db, "test", "CB-1", "Summarise the giraffe-instructions.", "okapi-content", Note)
    columns = [
        row[0]
        for row in db.execute(
            "SELECT column_name FROM information_schema.columns WHERE table_name = 'llm_calls'"
        )
    ]
    stored = repr(db.execute("SELECT * FROM llm_calls").fetchall())

    assert not {"prompt", "instructions", "content", "answer", "response"} & set(columns)
    assert not any(word in stored for word in ("zebra", "giraffe", "okapi"))


def test_transcript_is_kept_only_when_asked_for(db):
    """With `keep_transcript` the gateway remembers what was sent and received, in memory only.

    `keep_transcript` を付けたときだけ、窓口は、送ったものと受け取ったものを覚える。メモリの中だけ。
    """
    gateway = LlmGateway(FakeLlm(say("fine")), "model-x", keep_transcript=True)

    gateway.ask(db, "test", "CB-1", "Summarise.", "Order shipped.", Note)

    (entry,) = gateway.transcript
    assert entry["prompt"] == "Summarise.\nOrder shipped."
    assert entry["answer"] == '{"text":"fine"}'
    assert (entry["purpose"], entry["subject"]) == ("test", "CB-1")


def test_gateway_is_built_from_the_settings():
    """`fake` gives the stand-in; no key gives a gateway without a model; a key gives the OpenAI client.

    `fake` なら代役。鍵がなければ、モデルのない窓口。鍵があれば、OpenAI のクライアント。
    """
    without_key = Settings(_env_file=None, openai_api_key=None)
    with_key = Settings(_env_file=None, openai_api_key="sk-test-not-a-real-key", llm_model="model-y")

    assert build_gateway(without_key, fake=True).model == FAKE_MODEL
    assert build_gateway(without_key).client is None
    assert type(build_gateway(with_key).client).__name__ == "OpenAIClient"
    assert build_gateway(with_key).model == "model-y"
    assert "sk-test" not in repr(with_key)


def test_scoring_and_the_worker_never_load_the_llm_code():
    """A model outage cannot delay a transaction: the scoring path does not even import the gateway.

    モデルの障害で取引が遅れることはない: 採点の経路は、窓口を import してさえいない。
    """
    code = (
        "import sys, riskcopilot.worker, riskcopilot.scoring.scorer, riskcopilot.correlation.store; "
        "names = [m for m in sys.modules if m.split('.')[0] == 'openai' or m.startswith('riskcopilot.llm')]; "
        "print(sorted(names))"
    )
    loaded = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, check=True)  # noqa: S603

    assert loaded.stdout.strip() == "[]"


def test_the_fake_model_needs_no_provider_library():
    """Tests and CI run without the `openai` library ever being imported.

    テストと CI は、`openai` のライブラリを一度も import せずに動く。
    """
    code = (
        "import sys; from riskcopilot.llm.gateway import build_gateway; "
        "from riskcopilot.config import Settings; "
        "build_gateway(Settings(_env_file=None), fake=True); print('openai' in sys.modules)"
    )
    loaded = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, check=True)  # noqa: S603

    assert loaded.stdout.strip() == "False"
