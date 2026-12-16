"""A worker with nothing to do keeps its database connection in use (ADR 0043).

何もすることがないワーカーも、データベースの接続を使い続ける（ADR 0043）。
"""

from riskcopilot.stream import TRANSACTIONS_TOPIC
from riskcopilot.stream.memory import InMemoryBroker
from riskcopilot.worker import GROUP, PING_EVERY, run


class Heard:
    """A connection that notes every statement and passes it on. / 文をすべて書き留めて、そのまま渡す接続。"""

    def __init__(self, connection) -> None:
        """In: the real connection. / 入力: 本物の接続。"""
        self._connection = connection
        self.statements: list[str] = []

    def execute(self, query, *arguments, **options):
        """Note the statement and run it. / 文を書き留めて、実行する。"""
        self.statements.append(query)
        return self._connection.execute(query, *arguments, **options)

    def __getattr__(self, name: str):
        """Everything else is the real connection's. / ほかは、すべて本物の接続のもの。"""
        return getattr(self._connection, name)


def idle_run(connection, ping_every: float | None) -> Heard:
    """A worker on an empty topic for a third of a second. Out: what it said to the database.

    空のトピックの上で、3分の1秒だけ動くワーカー。出力: データベースに言ったこと。
    """
    broker, heard = InMemoryBroker(), Heard(connection)
    run(
        broker.consumer(TRANSACTIONS_TOPIC, GROUP), broker.producer(), heard,
        until_idle=0.3, poll_seconds=0.02, ping_every=ping_every,
    )  # fmt: skip
    return heard


def test_an_idle_worker_asks_the_database_a_question_again_and_again(app_connection):
    """With nothing arriving, something still travels on the connection every `ping_every` seconds.

    In staging the network dropped a connection nothing travelled on; the first event after 14 idle
    minutes ended the worker and waited 45 seconds for the next one.

    何も届かなくても、`ping_every` 秒ごとに、接続の上を何かが流れる。
    staging では、何も流れない接続をネットワークが切った。14 分待ったあとの最初のイベントは、ワーカーを
    終わらせ、次のワーカーを 45 秒待った。
    """
    heard = idle_run(app_connection, ping_every=0.05)

    assert heard.statements.count("SELECT 1") >= 2
    assert app_connection.info.transaction_status.name == "IDLE"


def test_the_question_is_asked_well_inside_the_four_minutes_a_silent_connection_is_given():
    """The interval a worker ships with is far below the idle limit of the network in staging.

    出荷時の間隔は、staging のネットワークが黙った接続に許す時間より、十分に短い。
    """
    assert PING_EVERY <= 60


def test_a_worker_told_not_to_ask_says_nothing_while_idle(app_connection):
    """`ping_every=None` leaves the connection silent, as before.

    `ping_every=None` なら、前と同じく何も言わない。
    """
    assert idle_run(app_connection, ping_every=None).statements == []
