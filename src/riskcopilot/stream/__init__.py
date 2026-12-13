"""The event stream: how protected events travel from ingestion to the worker.

Only two small interfaces are used by the rest of the code, `Producer` and `Consumer` (bus.py).
`memory.py` implements them in memory for tests and CI; `kafka.py` implements them on Redpanda or
any other broker that speaks the Kafka protocol.

イベントストリーム: 保護したイベントが、取り込みからワーカーへ届く道。

ほかのコードが使うのは、小さな窓口2つだけ: `Producer` と `Consumer`（bus.py）。
`memory.py` は、テストと CI のために、それをメモリの上に実装する。`kafka.py` は、Redpanda など、
Kafka のプロトコルを話すブローカーの上に実装する。
"""

from riskcopilot.stream.bus import TRANSACTIONS_DEAD_LETTERS, TRANSACTIONS_TOPIC, Consumer, Message, Producer

__all__ = ["TRANSACTIONS_DEAD_LETTERS", "TRANSACTIONS_TOPIC", "Consumer", "Message", "Producer"]
