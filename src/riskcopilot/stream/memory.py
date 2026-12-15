"""The event stream in memory, for tests and CI.

It behaves like a broker in the ways the code depends on: messages keep their order, each group
has its own committed offset, a consumer starts after its group's committed offset, and a message
that was polled but not committed is delivered again to the next consumer of the group.

メモリの上のイベントストリーム。テストと CI で使う。

コードが頼っている点では、ブローカーと同じ動きをする: メッセージは順番を保ち、グループごとに
確定した offset があり、consumer はグループの確定した offset の次から読み始め、受け取ったが
確定しなかったメッセージは、そのグループの次の consumer にもう一度届く。
"""

import time

from riskcopilot.stream.bus import Message


class InMemoryBroker:
    """Holds the topics and the committed offsets of every group.

    トピックと、グループごとの確定した offset を持つ。
    """

    def __init__(self) -> None:
        """Start with no topics.

        トピックのない状態で始める。
        """
        self.topics: dict[str, list[Message]] = {}
        self.committed: dict[tuple[str, str], int] = {}

    def producer(self) -> "InMemoryProducer":
        """A producer that writes to this broker.

        このブローカーに書き込む producer。
        """
        return InMemoryProducer(self)

    def consumer(self, topic: str, group: str) -> "InMemoryConsumer":
        """A consumer of `topic` for `group`, starting after the group's committed offset.

        `group` として `topic` を受け取る consumer。グループの確定した offset の次から始まる。
        """
        return InMemoryConsumer(self, topic, group)


class InMemoryProducer:
    """Appends messages to the broker's topics. Nothing is lost, so `flush` has nothing to do.

    メッセージをブローカーのトピックに足す。失われるものがないので、`flush` は何もしない。
    """

    def __init__(self, broker: InMemoryBroker) -> None:
        """Remember the broker.

        ブローカーを覚えておく。
        """
        self._broker = broker

    def publish(self, topic: str, key: str, value: bytes, headers: dict[str, str] | None = None) -> None:
        """Append one message to `topic`.

        メッセージ1件を `topic` に足す。
        """
        messages = self._broker.topics.setdefault(topic, [])
        carried = tuple((headers or {}).items())
        messages.append(Message(topic, key, value, 0, len(messages), carried, int(time.time() * 1000)))

    def flush(self) -> None:
        """Nothing to wait for.

        待つものがない。
        """


class InMemoryConsumer:
    """Reads one topic for one group.

    1つのトピックを、1つのグループとして読む。
    """

    def __init__(self, broker: InMemoryBroker, topic: str, group: str) -> None:
        """Start after the offset the group has committed (at the first message for a new group).

        グループが確定した offset の次から始める（新しいグループなら、最初のメッセージから）。
        """
        self._broker = broker
        self._topic = topic
        self._group = group
        self._next = broker.committed.get((topic, group), 0)

    def poll(self, timeout: float) -> Message | None:
        """The next message of the topic, or None when the end is reached. It does not wait.

        トピックの次のメッセージ。終わりに達していれば None。待たない。
        """
        messages = self._broker.topics.get(self._topic, [])
        if self._next >= len(messages):
            return None
        self._next += 1
        return messages[self._next - 1]

    def commit(self, message: Message) -> None:
        """Record that the group has handled everything up to and including `message`.

        グループが `message` までをすべて処理し終えたことを記録する。
        """
        self._broker.committed[(self._topic, self._group)] = message.offset + 1

    def close(self) -> None:
        """Nothing to release.

        手放すものがない。
        """
