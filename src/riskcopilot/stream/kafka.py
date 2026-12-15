"""The event stream on a Kafka-protocol broker (Redpanda locally).

The producer waits for the broker's acknowledgement of every message (`acks=all`) and is
idempotent, so a retry inside the client cannot write a message twice. The consumer never commits
by itself: the worker commits an offset only after the database transaction that used the message
has been committed. A crash between the two makes the message arrive again, never disappear.

Kafka のプロトコルを話すブローカー（手元では Redpanda）の上のイベントストリーム。

producer は、メッセージごとにブローカーの受け取りの確認を待ち（`acks=all`）、冪等にしてある。
クライアントの中での再試行で、メッセージが2回書かれることはない。consumer は、自分からは
offset を確定しない: ワーカーが、そのメッセージを使ったデータベースのトランザクションを確定した
あとでだけ、offset を確定する。その間で落ちた場合、メッセージはもう一度届く。消えることはない。
"""

from confluent_kafka import Consumer as _KafkaConsumer
from confluent_kafka import KafkaException, TopicPartition
from confluent_kafka import Producer as _KafkaProducer
from confluent_kafka.admin import AdminClient, NewTopic

from riskcopilot.stream.bus import Message


def ensure_topics(bootstrap: str, topics: list[str]) -> None:
    """Create the topics that do not exist yet (one partition, one replica: a single local broker).

    まだないトピックを作る（パーティション1つ、複製1つ: 手元のブローカーは1台）。
    """
    admin = AdminClient({"bootstrap.servers": bootstrap})
    existing = admin.list_topics(timeout=10).topics
    missing = [
        NewTopic(name, num_partitions=1, replication_factor=1) for name in topics if name not in existing
    ]
    for future in admin.create_topics(missing).values() if missing else []:
        future.result(timeout=15)


class KafkaProducer:
    """Sends messages to a Kafka-protocol broker and makes sure they arrived.

    Kafka のプロトコルを話すブローカーにメッセージを送り、届いたことを確かめる。
    """

    def __init__(self, bootstrap: str) -> None:
        """Connect to the broker at `bootstrap` ("host:port").

        `bootstrap`（"ホスト:ポート"）のブローカーにつなぐ。
        """
        self._producer = _KafkaProducer(
            {"bootstrap.servers": bootstrap, "enable.idempotence": True, "acks": "all", "linger.ms": 20}
        )
        self._failures = 0

    def publish(self, topic: str, key: str, value: bytes, headers: dict[str, str] | None = None) -> None:
        """Queue one message. Delivery is confirmed in `flush`.

        メッセージ1件を送る予定に入れる。届いたことは `flush` で確かめる。
        """
        while True:
            try:
                carried = [(name, text.encode()) for name, text in (headers or {}).items()]
                self._producer.produce(
                    topic, key=key.encode(), value=value, headers=carried, on_delivery=self._delivered
                )
                break
            except BufferError:
                # The client's queue is full: let it send what it has, then try again.
                # クライアントの待ち行列がいっぱい。たまっている分を送らせてから、もう一度試す。
                self._producer.poll(0.5)
        self._producer.poll(0)

    def _delivered(self, error, message) -> None:
        """Called by the client for every message: count the ones the broker did not accept.

        クライアントがメッセージごとに呼ぶ: ブローカーが受け取らなかったものを数える。
        """
        if error is not None:
            self._failures += 1

    def flush(self) -> None:
        """Wait for every queued message. Raises RuntimeError if any was not acknowledged.

        送る予定に入れたメッセージをすべて待つ。確認されなかったものがあれば RuntimeError を出す。
        """
        left = self._producer.flush(30)
        failures, self._failures = self._failures, 0
        if left or failures:
            raise RuntimeError(f"{left + failures} messages were not acknowledged by the broker")


class KafkaConsumer:
    """Reads one topic for one group, from the group's committed offset (or from the start).

    1つのトピックを、1つのグループとして読む。グループの確定した offset から（なければ最初から）。
    """

    def __init__(self, bootstrap: str, topic: str, group: str) -> None:
        """Join `group` and subscribe to `topic`.

        `group` に入り、`topic` を受け取り始める。
        """
        self._consumer = _KafkaConsumer(
            {
                "bootstrap.servers": bootstrap,
                "group.id": group,
                "enable.auto.commit": False,
                "auto.offset.reset": "earliest",
            }
        )
        self._consumer.subscribe([topic])

    def poll(self, timeout: float) -> Message | None:
        """The next message, or None if none arrives within `timeout` seconds.

        次のメッセージ。`timeout` 秒のうちに届かなければ None。
        """
        received = self._consumer.poll(timeout)
        if received is None:
            return None
        if received.error():
            raise KafkaException(received.error())
        key = (received.key() or b"").decode()
        carried = tuple((name, (text or b"").decode()) for name, text in received.headers() or [])
        # The broker's record of when the message was produced; 0 or less means it has none.
        # ブローカーが持つ、メッセージが作られた時刻。0 以下は、時刻がないという意味。
        published = received.timestamp()[1]
        return Message(
            received.topic(),
            key,
            received.value(),
            received.partition(),
            received.offset(),
            carried,
            published if published > 0 else None,
        )

    def commit(self, message: Message) -> None:
        """Commit the group's offset just after `message`, and wait for the broker's answer.

        グループの offset を `message` の次の位置に確定し、ブローカーの返事を待つ。
        """
        position = TopicPartition(message.topic, message.partition, message.offset + 1)
        self._consumer.commit(offsets=[position], asynchronous=False)

    def close(self) -> None:
        """Leave the group.

        グループから抜ける。
        """
        self._consumer.close()
