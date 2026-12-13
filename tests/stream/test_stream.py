"""The event stream: the in-memory stand-in, and the same behaviour on a real broker.

イベントストリーム: メモリ上の代役と、本物のブローカーでの同じ動き。
"""

import os
import uuid

import pytest

from riskcopilot.config import Settings
from riskcopilot.stream.memory import InMemoryBroker


def drain(consumer, first_wait: float = 0.0) -> list:
    """Every message the consumer can get now.

    いま consumer が受け取れるメッセージすべて。
    """
    messages = []
    while (message := consumer.poll(first_wait if not messages else 1.0)) is not None:
        messages.append(message)
    return messages


def test_messages_keep_their_order_and_each_group_reads_all_of_them():
    """Two groups each receive every message, in the order it was published.

    2つのグループはそれぞれ、すべてのメッセージを、出された順に受け取る。
    """
    broker = InMemoryBroker()
    producer = broker.producer()
    for number in range(5):
        producer.publish("t", f"k{number}", str(number).encode())

    first = drain(broker.consumer("t", "one"))
    second = drain(broker.consumer("t", "two"))

    assert [m.value for m in first] == [b"0", b"1", b"2", b"3", b"4"]
    assert [m.offset for m in second] == [0, 1, 2, 3, 4]


def test_uncommitted_messages_are_delivered_again():
    """What a group polled but did not commit comes again to its next consumer (at least once).

    グループが受け取ったが確定しなかったものは、そのグループの次の consumer にもう一度届く（少なくとも1回）。
    """
    broker = InMemoryBroker()
    producer = broker.producer()
    for number in range(5):
        producer.publish("t", "k", str(number).encode())
    consumer = broker.consumer("t", "g")
    seen = drain(consumer)
    consumer.commit(seen[1])

    again = drain(broker.consumer("t", "g"))

    assert [m.value for m in again] == [b"2", b"3", b"4"]


@pytest.fixture
def bootstrap():
    """The address of a reachable Kafka-protocol broker, or skip (fail when REQUIRE_STREAM=1).

    つながる Kafka プロトコルのブローカーのアドレス。つながらなければ飛ばす（REQUIRE_STREAM=1 なら失敗）。
    """
    from confluent_kafka.admin import AdminClient

    address = Settings().kafka_bootstrap
    try:
        AdminClient({"bootstrap.servers": address, "log_level": 0}).list_topics(timeout=3)
    except Exception:
        if os.environ.get("REQUIRE_STREAM") == "1":
            raise
        pytest.skip("no broker reachable (start it with `make stream`)")
    return address


def test_real_broker_resumes_after_the_commit_and_replays_for_a_new_group(bootstrap):
    """On Redpanda: a restarted consumer continues after its commit; a new group starts at the beginning.

    Redpanda で: 再起動した consumer は確定した位置の次から続け、新しいグループは最初から読む。
    """
    from riskcopilot.stream.kafka import KafkaConsumer, KafkaProducer, ensure_topics

    topic = f"test.{uuid.uuid4().hex[:10]}"
    ensure_topics(bootstrap, [topic])
    ensure_topics(bootstrap, [topic])
    producer = KafkaProducer(bootstrap)
    for number in range(200):
        producer.publish(topic, f"CUST-{number % 5}", str(number).encode())
    producer.flush()

    consumer = KafkaConsumer(bootstrap, topic, "group-one")
    received = drain(consumer, first_wait=10.0)
    consumer.commit(received[119])
    consumer.close()
    resumed = KafkaConsumer(bootstrap, topic, "group-one")
    next_message = resumed.poll(10.0)
    resumed.close()
    replay = KafkaConsumer(bootstrap, topic, "group-two")
    first_again = replay.poll(10.0)
    replay.close()

    assert [m.value for m in received] == [str(n).encode() for n in range(200)]
    assert received[7].key == "CUST-2"
    assert next_message.offset == 120
    assert first_again.offset == 0
