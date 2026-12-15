"""Numbers the processes give out about themselves, for Prometheus to collect.

The business numbers (alerts, cases, disputes, deadlines, tokens and cost) are counted from the
database, where they are stored anyway. What a process is doing right now is not in the database:
how long an API request took, how long a transaction waited for its score, how many events the
worker set aside. Those are kept here, in the memory of the process, and served on a port of
their own in the text format Prometheus reads.

Rules:

- **No value of a record is ever a label.** A label is one of a few fixed words: a method, a
  route as written in the code ("/api/cases/{case_id}", never "/api/cases/123"), a status, an
  outcome. An ID, a token or a person as a label would both leak it and create a series per value.
- **A port of its own, off by default.** The numbers are not served on the port people use, and
  not at all unless METRICS_PORT is set. Tests build many applications in one process and none
  of them opens a port.
- **Counting never stops the work.** If the port cannot be opened (another worker on the same
  machine has it), the process says so and carries on without being collected.

プロセスが、自分について出す数字。Prometheus が集める。

業務の数字（alert、case、dispute、期限、トークンと費用）は、データベースから数える。どのみち、そこに
保存されているため。プロセスがいま何をしているかは、データベースにない: API のリクエストに何秒かかったか、
取引がスコアを何秒待ったか、worker が何件を脇に置いたか。それをここで、プロセスのメモリに持ち、専用の
ポートから、Prometheus が読む文字の形式で出す。

決まり:

- **記録の値を、label にしない。** label は、決まったいくつかの言葉のどれか: メソッド、コードに書いた
  とおりの route（"/api/cases/{case_id}"。"/api/cases/123" ではない）、状態、結果。ID・トークン・人を
  label にすると、それが漏れるうえに、値ごとに系列ができてしまう。
- **専用のポート。既定では出さない。** 数字は、人が使うポートからは出さない。METRICS_PORT を設定しない
  かぎり、どこからも出さない。テストは1つのプロセスでアプリをいくつも作るが、どれもポートを開けない。
- **数えることが、仕事を止めない。** ポートを開けられないとき（同じ機械の別の worker が使っている）は、
  そう言って、集められないまま仕事を続ける。
"""

import logging
import time
from collections.abc import Sequence

from prometheus_client import (
    CollectorRegistry,
    Counter,
    Gauge,
    Histogram,
    disable_created_metrics,
    start_http_server,
)

from riskcopilot.stream.bus import Message

logger = logging.getLogger(__name__)

# Without the extra series that only say when each counter was first used.
# 各カウンターが最初に使われた時刻を言うだけの、余分な系列は出さない。
disable_created_metrics()

# A registry of our own: what is served is exactly what is defined below, nothing a library adds.
# 自前の登録簿: 出すのは、下で定義したものだけ。ライブラリが勝手に足すものは出ない。
REGISTRY = CollectorRegistry()

# The words a label may take. Anything else is replaced, so that a mistake cannot become a new series.
# label に入れてよい言葉。それ以外は置き換える。間違いが、新しい系列にならないようにするため。
METHODS = frozenset({"GET", "POST", "PUT", "PATCH", "DELETE"})
EVENT_OUTCOMES = ("stored", "duplicate", "dead_letter")
UNMATCHED = "unmatched"
OTHER = "other"

API_SECONDS = Histogram(
    "riskcopilot_api_request_seconds",
    "Seconds an API request took, by method, route as written in the code, and status.",
    ["method", "route", "status"],
    buckets=(0.01, 0.025, 0.05, 0.1, 0.25, 0.5, 1, 2.5, 5, 8, 12, 20, 30),
    registry=REGISTRY,
)
WORKER_EVENTS = Counter(
    "riskcopilot_worker_events",
    "Transaction events the worker handled, by what became of them.",
    ["outcome"],
    registry=REGISTRY,
)
WORKER_ALERTS = Counter(
    "riskcopilot_worker_alerts", "Alerts the worker raised on newly stored transactions.", registry=REGISTRY
)
WORKER_WAIT_SECONDS = Histogram(
    "riskcopilot_worker_event_to_commit_seconds",
    "Seconds from an event being put on the stream to its transaction and score being committed.",
    buckets=(0.005, 0.01, 0.025, 0.05, 0.1, 0.25, 0.5, 1, 2, 5, 15, 60, 300, 1800),
    registry=REGISTRY,
)
WORKER_COMMITS = Counter(
    "riskcopilot_worker_commits", "Database commits of the worker (one per batch).", registry=REGISTRY
)
WORKER_LAST_COMMIT = Gauge(
    "riskcopilot_worker_last_commit_timestamp_seconds",
    "When the worker last committed a batch, as seconds since 1970.",
    registry=REGISTRY,
)
RELEASE = Gauge(
    "riskcopilot_release_info",
    "The release a process runs: always 1, the release is in the labels.",
    ["service", "model_version", "rules_version", "commit"],
    registry=REGISTRY,
)


def serve(port: int | None, host: str = "127.0.0.1") -> bool:
    """Serve the numbers of this process on a port of their own. Out: whether the port is open.

    Without a port, nothing is served. A port that cannot be opened is reported and not retried:
    the process carries on.

    このプロセスの数字を、専用のポートから出す。出力: ポートが開いたかどうか。

    ポートの指定がなければ、何も出さない。開けられなかったポートは、そう報告するだけで、やり直さない:
    プロセスは、仕事を続ける。
    """
    if not port:
        return False
    try:
        start_http_server(port, addr=host, registry=REGISTRY)
    except OSError as error:
        logger.warning("metrics are not served: port %s on %s could not be opened (%s)", port, host, error)
        return False
    logger.info("metrics served on %s:%s", host, port)
    return True


def running(service: str, model_version: str = "", rules_version: str = "", commit: str = "") -> None:
    """Say which release this process runs. / このプロセスが、どのリリースを動かしているかを出す。"""
    RELEASE.labels(service, model_version or "none", rules_version or "none", commit or "unknown").set(1)


def observe_request(method: str, route: str, status: int, seconds: float) -> None:
    """Count one API request. `route` is the route as written in the code, or empty when none matched.

    Example: ("GET", "/api/cases/{case_id}", 200, 0.012). An address that matched no route is
    counted under "unmatched", whatever it was: what a stranger types never becomes a label.

    API のリクエスト1件を数える。`route` は、コードに書いたとおりの route。どれにも合わなければ空。

    どの route にも合わなかったアドレスは、何であっても "unmatched" として数える:
    知らない人が打った文字が、label になることはない。
    """
    API_SECONDS.labels(method if method in METHODS else OTHER, route or UNMATCHED, str(status)).observe(
        seconds
    )


class WorkerMetrics:
    """What the worker tells this module while it runs. / worker が、動きながらこのモジュールに伝えること。"""

    def event(self, outcome: str, alert: bool = False) -> None:
        """One event was handled: "stored", "duplicate" or "dead_letter"; `alert` if it raised one.

        イベント1件を処理した: "stored"・"duplicate"・"dead_letter" のどれか。alert を出したなら `alert`。
        """
        WORKER_EVENTS.labels(outcome if outcome in EVENT_OUTCOMES else OTHER).inc()
        if alert:
            WORKER_ALERTS.inc()

    def committed(self, messages: Sequence[Message]) -> None:
        """A batch was committed: every message in it has waited from its publication until now.

        A message without a publication time (an old test broker) is counted in the commit only.

        まとまりを確定した: 中のメッセージはどれも、ストリームに置かれてからいままで待ったことになる。

        置かれた時刻を持たないメッセージ（古いテスト用のブローカー）は、確定の回数にだけ数える。
        """
        now = time.time()
        for message in messages:
            if message.published_ms is not None:
                WORKER_WAIT_SECONDS.observe(max(0.0, now - message.published_ms / 1000))
        WORKER_COMMITS.inc()
        WORKER_LAST_COMMIT.set(now)
