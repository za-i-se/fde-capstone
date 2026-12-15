"""The two interfaces of the event stream, and the names of its topics.

The stream is "at least once": after a crash or a retry, a message can be delivered again. It is
never assumed to deliver exactly once. Whoever consumes must give the same result when it sees a
message twice (design principle 5); the worker does so with the primary key of the table.

A consumer belongs to a group. The broker remembers, per group, how far the group has read (the
committed offset). A consumer that restarts continues from there, and a new group starts from the
first message, which is how events are replayed.

イベントストリームの窓口2つと、トピックの名前。

ストリームは「少なくとも1回」届く: 障害や再試行のあと、同じメッセージがもう一度届くことがある。
ちょうど1回届くとは、決して仮定しない。受け取る側は、同じメッセージを2回見ても同じ結果に
ならなければならない（設計の原則5）。ワーカーは、表の主キーでそれを実現する。

受け取る側（consumer）は、グループに属する。ブローカーは、グループごとに、どこまで読んだか
（確定した offset）を覚えている。再起動した consumer はそこから続け、新しいグループは最初の
メッセージから始める。イベントの再生は、これで行う。
"""

from dataclasses import dataclass
from typing import Protocol

# Protected transaction events, as JSON of `models.TransactionEvent`. The key is the customer
# reference, so that one customer's transactions stay in order when the topic has many partitions.
# 保護した取引のイベント。`models.TransactionEvent` の JSON。キーは顧客の参照番号。トピックを
# 複数のパーティションに分けたときにも、1人の顧客の取引の順番が保たれるようにするため。
TRANSACTIONS_TOPIC = "transactions.v1"
# Messages the worker could not use. They are kept here instead of being dropped (NFR-16).
# ワーカーが使えなかったメッセージ。捨てずに、ここに残す（NFR-16）。
TRANSACTIONS_DEAD_LETTERS = "transactions.v1.dead-letters"


@dataclass(frozen=True)
class Message:
    """One message as a consumer receives it.

    consumer が受け取るメッセージ1件。
    """

    topic: str
    key: str
    value: bytes
    partition: int
    offset: int
    headers: tuple[tuple[str, str], ...] = ()
    # When the message was put on the stream, in milliseconds since 1970 (None: not known).
    # メッセージがストリームに置かれた時刻。1970 年からのミリ秒（None: 分からない）。
    published_ms: int | None = None


class Producer(Protocol):
    """Sends messages to topics.

    メッセージをトピックに送る。
    """

    def publish(self, topic: str, key: str, value: bytes, headers: dict[str, str] | None = None) -> None:
        """Queue one message for `topic`. It is on the stream for certain only after `flush`.

        `headers` travel with the message (the trace it belongs to, see `riskcopilot.tracing`).

        メッセージ1件を `topic` あてに送る予定に入れる。確実にストリームに載るのは、`flush` のあと。
        `headers` は、メッセージと一緒に運ばれる（どのトレースに属するか。`riskcopilot.tracing` を参照）。
        """
        ...

    def flush(self) -> None:
        """Wait until every queued message is acknowledged by the broker. Raises if one was not.

        送る予定に入れたメッセージがすべて、ブローカーに受け取られるまで待つ。1件でも受け取られなければ、例外を出す。
        """
        ...


class Consumer(Protocol):
    """Receives the messages of one topic on behalf of one group.

    1つのトピックのメッセージを、1つのグループとして受け取る。
    """

    def poll(self, timeout: float) -> Message | None:
        """The next message, or None if none arrives within `timeout` seconds.

        次のメッセージ。`timeout` 秒のうちに届かなければ None。
        """
        ...

    def commit(self, message: Message) -> None:
        """Tell the broker that the group has handled everything up to and including `message`.

        グループが `message` までをすべて処理し終えたことを、ブローカーに伝える。
        """
        ...

    def close(self) -> None:
        """Leave the group and release the connection.

        グループから抜け、接続を手放す。
        """
        ...
