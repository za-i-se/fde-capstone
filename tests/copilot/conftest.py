"""Shared by the copilot tests: the loaded data with people, and a copilot whose model is scripted.

コパイロットのテストで共有するもの: 取り込んだデータと登場人物、
そして、台本どおりに動くモデルを持つコパイロット。
"""

from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime

import pytest

from riskcopilot.actions.simulator import Simulator
from riskcopilot.actions.workflow import Workflow
from riskcopilot.copilot.chat import ChatReply, Copilot, Reply
from riskcopilot.copilot.lookahead import likely_calls
from riskcopilot.copilot.tools import Toolbox
from riskcopilot.llm.client import ToolCall
from riskcopilot.llm.fake import FakeLlm
from riskcopilot.llm.gateway import LlmGateway
from riskcopilot.retrieval.search import Retriever
from tests.access.conftest import World, audit_of, world  # noqa: F401


def call(name: str, **arguments) -> list[ToolCall]:
    """One tool call as the model would make it. / モデルが行う形の、道具の呼び出し1つ。"""
    return [ToolCall(f"call-{name}", name, arguments)]


def say(*statements: tuple[str, list[str]]) -> Reply:
    """A final answer of statements, each (text, sources). / 最終の答え。文と出どころの組の並び。"""
    return Reply.model_validate({"statements": [{"text": t, "sources": s} for t, s in statements]})


@dataclass
class Desk:
    """A copilot on the test data with a scripted model, and what the tests look at afterwards.

    テストデータにつないだ、台本どおりのモデルを持つコパイロットと、テストがあとで見るもの。
    """

    world: World
    now: datetime
    copilot: Copilot
    model: FakeLlm

    def ask(self, user_id: str, message: str, **options) -> ChatReply:
        """Ask and commit, as one request of the API does. / API のリクエスト1件と同じく、尋ねて確定する。"""
        reply = self.copilot.answer(self.world.app, user_id, message, now=self.now, **options)
        self.world.app.commit()
        return reply

    def tool_results(self) -> list[str]:
        """What the model was handed back from tools in its last step.

        直近の段階で、モデルに戻された道具の結果。
        """
        return [item["output"] for item in self.model.conversations[-1] if "result" in item]


@pytest.fixture(scope="module")
def stage(world):  # noqa: F811
    """The world and the moment its data ends. / 舞台と、そのデータが終わる時点。"""
    return world, world.owner.execute("SELECT max(occurred_at) FROM transactions").fetchone()[0]


@pytest.fixture
def desk(stage) -> Callable[..., Desk]:
    """Build a desk whose model plays the given moves in order; what a test stored is removed afterwards.

    A move is a list of tool calls, a final `Reply`, or a function of the conversation so far that
    returns one of the two. With `fail_with` the model raises instead.

    与えた手を順に打つモデルを持つ窓口を作る。テストが保存したものは、あとで消す。
    手は、道具の呼び出しの並び、最終の `Reply`、または、ここまでの会話を受け取ってどちらかを返す関数。
    `fail_with` を付けると、モデルは代わりに例外を出す。
    """
    scene, now = stage

    def build(*moves, fail_with: Exception | None = None, lookahead: bool = False) -> Desk:
        """Make the desk for one test; the tools run ahead of the model only with `lookahead`.

        テスト1件のための窓口を作る。モデルより先に道具を実行するのは、`lookahead` のときだけ。
        """
        waiting = list(moves)

        def steps(items, shape):
            """Play the next move. / 次の手を打つ。"""
            move = waiting.pop(0) if waiting else say()
            return move(items) if callable(move) else move

        model = FakeLlm(steps=steps, fail_with=fail_with)
        gateway = LlmGateway(model, "fake", keep_transcript=True)
        workflow = Workflow(scene.access, Simulator())
        toolbox = Toolbox(scene.access, workflow, Retriever(None, None), gateway)
        ahead = likely_calls if lookahead else (lambda message, subject: [])
        return Desk(scene, now, Copilot(scene.access, gateway, toolbox, ahead), model)

    yield build
    scene.app.rollback()
    scene.owner.rollback()
    scene.owner.execute("SET session_replication_role = replica")
    scene.owner.execute(
        "TRUNCATE chat_messages, conversations, simulator.operations, case_events, action_approvals, actions"
    )
    scene.owner.execute("SET session_replication_role = DEFAULT")
    scene.owner.commit()
