"""Load tests on one machine: the scoring path (steady and in a burst) and the copilot with 50 people.

What these numbers are for. One laptop runs the load generator, the worker, the API, the database
and the broker, so the transactions per second and the milliseconds measured here say nothing
about production. What does carry over: where the first bottleneck is and why, how a fix changes
the numbers on the same machine, and that under more load than it can take the path loses
nothing and stores nothing twice.

How the scoring path is loaded and measured:

- The events are real ones: the small dataset is taken through ingestion (protected, tokenised),
  and its events are sent again under new transaction IDs, each round a few days later.
- They are sent by the clock (open loop): event number n is due at its own time whether or not
  the system has kept up. A generator that waits for the system slows down with it, and the
  delays it then reports are better than what a customer would see.
- The delay of a transaction is from the time it was due to be sent until the database
  transaction that holds its score was committed and the worker's place in the stream was
  confirmed. The worker reports this through `on_commit`; it runs in a process of its own.
- Everything runs in a throwaway database and on a throwaway topic, removed at the end.

Run with `make load`. The result is docs/evidence/load-test.json. Decision record: docs/adr/0028.

1台の機械での負荷テスト: 採点の経路（一定の負荷と急増）と、コパイロット（50人）。

この数字が何のためのものか。負荷をかける側、ワーカー、API、データベース、ブローカーが、ノート PC 1台で動く。
だから、ここで測った1秒あたりの件数やミリ秒は、本番について何も言えない。持ち出せるのは次のこと:
最初に詰まる場所とその理由、同じ機械で直す前と後の数字の変化、そして、処理しきれない負荷のもとでも
何も失わず、二重に保存しないこと。

採点の経路への負荷のかけ方と測り方:

- イベントは本物: 小さいデータセットを取り込み（保護し、トークンにする）、そのイベントを、新しい取引 ID で
  送り直す。1周ごとに、日時を数日あとへずらす。
- 時計どおりに送る（open loop）: n 番めのイベントは、システムが追いついていなくても、決まった時刻に送る。
  システムを待つ方式では、システムが遅くなると負荷も下がり、報告される遅延が、利用者が見るものより良くなる。
- 取引の遅延は、送る予定の時刻から、そのスコアを含むデータベースのトランザクションが確定し、ワーカーの
  ストリーム上の位置が確定するまで。ワーカーが `on_commit` で報告する。ワーカーは、専用のプロセスで動かす。
- すべて、使い捨てのデータベースと使い捨てのトピックで行い、終わったら消す。

`make load` で実行する。結果は docs/evidence/load-test.json。決定の記録: docs/adr/0028。
"""

from __future__ import annotations

import argparse
import contextlib
import cProfile
import csv
import json
import os
import platform
import pstats
import random
import secrets
import shutil
import subprocess
import sys
import tempfile
import threading
import time
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from pathlib import Path

import httpx
import psycopg
import uvicorn

from datagen.build import generate, write
from datagen.config import GenConfig
from datagen.paysim import synthetic_base
from riskcopilot import worker
from riskcopilot.access.control import Access
from riskcopilot.access.roles import ANALYST
from riskcopilot.access.sessions import set_password
from riskcopilot.access.users import create_user, grant_role, seed_demo_users
from riskcopilot.api.main import create_app
from riskcopilot.api.routes import CONSOLE_HEADER
from riskcopilot.api.services import Services
from riskcopilot.config import Settings, get_settings
from riskcopilot.copilot.chat import Reply
from riskcopilot.correlation.store import correlate
from riskcopilot.ingestion import runner
from riskcopilot.llm.client import ToolCall
from riskcopilot.llm.fake import FakeLlm
from riskcopilot.llm.gateway import LlmGateway
from riskcopilot.monitoring.metrics import WorkerMetrics
from riskcopilot.protection import Tokenizer
from riskcopilot.retrieval.indexer import sync_chunks
from riskcopilot.retrieval.search import Retriever
from riskcopilot.scoring.history import rebuild_state
from riskcopilot.scoring.model import LinearModel
from riskcopilot.scoring.scorer import Scorer
from riskcopilot.stream import TRANSACTIONS_TOPIC
from riskcopilot.stream.kafka import KafkaConsumer, KafkaProducer, ensure_topics
from riskcopilot.stream.memory import InMemoryBroker
from scripts.failure_drills import NEEDED, TOKEN_KEY, VAULT_KEY, count, counts, docker, scratch_database

ROOT = Path(__file__).resolve().parent.parent
EVIDENCE = ROOT / "docs" / "evidence" / "load-test.json"

# The brief's 25 million transactions a day, as a rate: 25,000,000 / 86,400 seconds.
# 課題文の「1日 2,500 万件」を、1秒あたりに直した値: 25,000,000 / 86,400 秒。
STEADY_RATE = 290
SENT_AT = "load-due-ns"
# Free space below which no test starts: the broker stops when the disk is full.
# これより空きが少なければ、試験を始めない: ディスクがいっぱいになると、ブローカーが止まる。
MIN_FREE_GB = 3.0
WORKER_DATABASE = "LOAD_WORKER_DATABASE"
# The load generator for the API, run with `uvx` at this version (not a dependency of the project).
# API に負荷をかける道具。`uvx` でこの版を動かす（プロジェクトの依存には入れない）。
LOCUST_VERSION = "2.48.0"
PORT = 8011
HEADERS = {"X-Requested-With": CONSOLE_HEADER}
QUESTIONS = (
    "Which open disputes will miss their response deadline in the next 48 hours?",
    "Why did merchant M-20431's refund rate triple this week? Is it fraud, an operational issue or abuse?",
    "Which fraud rings are active right now, and how many cases does each have?",
    "What evidence is needed to contest a dispute about goods that were not received?",
)


class Capture:
    """A producer that keeps what it is given, so that ingestion's events can be sent again later.

    渡されたものを覚えておく producer。取り込みが作ったイベントを、あとで送り直すため。
    """

    def __init__(self) -> None:
        """Start with nothing kept. / 何も持たずに始める。"""
        self.events: list[tuple[str, bytes]] = []

    def publish(self, topic: str, key: str, value: bytes, headers: dict[str, str] | None = None) -> None:
        """Keep the event; nothing is sent. / イベントを覚える。何も送らない。"""
        self.events.append((key, value))

    def flush(self) -> None:
        """Nothing waits to be sent. / 送るのを待っているものはない。"""


def protected_events(folder: Path, database: dict) -> list[dict]:
    """Ingest the small dataset into the scratch database and return its transaction events.

    The merchants and the gateway log go into the database (the worker needs them); the
    transactions are not sent but returned, protected as ingestion leaves them.

    小さいデータセットを使い捨てのデータベースに取り込み、取引のイベントを返す。

    加盟店とゲートウェイのログは、データベースに入る（ワーカーが使う）。取引は送らずに返す。
    取り込みが保護したままの形で。
    """
    capture = Capture()
    tokenizer = Tokenizer(TOKEN_KEY)
    with psycopg.connect(database["owner"]) as owner:
        for source in runner.SOURCES:
            if source.name in NEEDED:
                runner.ingest_source(owner, source, folder, tokenizer, VAULT_KEY, None, capture)
    return [{"key": key, "event": json.loads(value)} for key, value in capture.events]


class Replay:
    """Sends the dataset's events again and again under new IDs, each round later in time.

    Round r adds r times the dataset's own length to every date, so each round looks to the
    scorer like the same days happening again later, not like every customer buying faster.

    データセットのイベントを、新しい ID で何度も送り直す。1周ごとに、日時をあとへずらす。

    r 周めでは、すべての日時に、データセットの長さの r 倍を足す。採点から見ると、同じ日々がもう一度
    あとで起きているように見える。すべての顧客の買い物が速くなったようには見えない。
    """

    def __init__(self, templates: list[dict], run: str) -> None:
        """Remember the events, ordered by time, and how long the dataset is.

        イベントを時刻の順に覚え、データセットの長さを求める。
        """
        self.templates = sorted(templates, key=lambda kept: kept["event"]["occurred_at"])
        times = [datetime.fromisoformat(kept["event"]["occurred_at"]) for kept in self.templates]
        self.times = times
        self.length = (times[-1] - times[0]) + timedelta(hours=1)
        self.run = run

    def event(self, number: int) -> tuple[str, bytes]:
        """The key and the body of event `number` (0, 1, 2, ...).

        `number` 番め（0、1、2、…）のイベントの、キーと本文。
        """
        round_, position = divmod(number, len(self.templates))
        event = dict(self.templates[position]["event"])
        suffix = f"-{self.run}{round_}"
        event["txn_id"] += suffix
        if event.get("refund_of"):
            event["refund_of"] += suffix
        event["occurred_at"] = (self.times[position] + round_ * self.length).isoformat()
        return self.templates[position]["key"], json.dumps(event).encode()


def due_times(phases: list[tuple[float, float]]) -> list[float]:
    """When each event is due, in seconds from the start, for phases of (seconds, events a second).

    それぞれのイベントを送る予定の時刻（開始からの秒）。区間は（秒数、1秒あたりの件数）の並び。
    """
    due, start = [], 0.0
    for seconds, rate in phases:
        due.extend(start + n / rate for n in range(int(seconds * rate)))
        start += seconds
    return due


def send(settings: Settings, topic: str, replay: Replay, due: list[float], first: int = 0) -> dict:
    """Send one event at each due time and wait until the broker has them all.

    Out: how many were sent, when sending began (seconds since the epoch), how late the generator
    itself was at worst, and the events sent in each second.

    予定の時刻ごとに1件ずつ送り、ブローカーが全部を受け取るまで待つ。

    出力: 送った数、送り始めた時刻（エポックからの秒）、送る側自身のいちばん大きな遅れ、1秒ごとに送った数。
    """
    producer = KafkaProducer(settings.kafka_bootstrap)
    bodies = [replay.event(first + n) for n in range(len(due))]
    began = time.time()
    latest, per_second = 0.0, {}
    for (key, value), at in zip(bodies, due, strict=True):
        wait = began + at - time.time()
        if wait > 0:
            time.sleep(wait)
        latest = max(latest, -wait)
        producer.publish(topic, key, value, {SENT_AT: str(int((began + at) * 1e9))})
        per_second[int(at)] = per_second.get(int(at), 0) + 1
    producer.flush()
    return {
        "sent": len(due),
        "began": began,
        "generator_latest_seconds": round(latest, 3),
        "sent_each_second": [per_second.get(second, 0) for second in range(int(due[-1]) + 1)],
    }


def run_worker(
    topic: str, group: str, out: Path, until_idle: float, batch: int, max_wait: float | None, profile: bool
) -> None:
    """One life of the scoring worker, in this process, writing every transaction's delay to `out`.

    Each line of `out` is "seconds since the epoch at the commit, delay in milliseconds".
    The connection string comes from the environment, never from the command line.

    採点ワーカーの1回の生涯を、このプロセスで動かす。取引ごとの遅延を `out` に書く。

    `out` の1行は「確定した時刻（エポックからの秒）、遅延（ミリ秒）」。
    接続の文字列は、コマンドラインではなく、環境変数から受け取る。
    """
    settings = get_settings()
    consumer = KafkaConsumer(settings.kafka_bootstrap, topic, group)
    with out.open("w") as lines, psycopg.connect(os.environ[WORKER_DATABASE]) as connection:

        def committed(messages: list) -> None:
            """Write the delay of every message this commit covered.

            この確定に含まれたメッセージごとに、遅延を書く。
            """
            now = time.time()
            for message in messages:
                due = dict(message.headers).get(SENT_AT)
                if due:
                    lines.write(f"{now:.3f},{(now - int(due) / 1e9) * 1000:.1f}\n")

        state, _ = rebuild_state(connection)
        connection.rollback()
        options = {} if max_wait is None else {"max_wait": max_wait if max_wait > 0 else None}
        profiler = cProfile.Profile() if profile else None
        report = (profiler.runcall if profiler else lambda call, *given, **named: call(*given, **named))(
            worker.run,
            consumer,
            KafkaProducer(settings.kafka_bootstrap),
            connection,
            until_idle,
            batch=batch,
            scorer=Scorer(LinearModel.load(), state),
            on_commit=committed,
            # Counted as in production, so that the measured delay includes the cost of counting.
            # 本番と同じように数える。測った遅延に、数える手間も含めるため。
            metrics=WorkerMetrics(),
            **options,
        )
        lines.write(f"#{json.dumps(report.__dict__)}\n")
        if profiler:
            lines.write(f"%{json.dumps(where_the_time_went(profiler, until_idle))}\n")
    consumer.close()


# Where a function of the worker's run belongs, by a part of its file name or its own name.
# ワーカーの実行に出てくる関数が、どの部分に属するか。ファイル名の一部か、関数名で決める。
PARTS = (
    ("waiting for the database to answer", ("psycopg", "pq.", "libpq", "wait_c", "_psycopg")),
    ("waiting for the stream", ("cimpl", "kafka", "poll")),
    ("scoring (features, rules, model)", ("scoring/",)),
    ("reading the event (validation)", ("pydantic", "models.py")),
)


def where_the_time_went(profiler: cProfile.Profile, idle_seconds: float) -> dict:
    """Seconds of the profiled run by part, from the time each function spent in itself.

    The seconds the worker waited idle at the end are taken off the stream's share.

    プロファイルした実行の秒数を、部分ごとに分ける。関数ごとの「自分自身で使った時間」から求める。

    最後に何もせず待っていた秒数は、ストリームの分から引く。
    """
    stats = pstats.Stats(profiler)
    parts = dict.fromkeys([name for name, _ in PARTS] + ["everything else in the worker"], 0.0)
    for (file, _, name), (_, _, own, _, _) in stats.stats.items():
        where = f"{file} {name}"
        part = next((part for part, marks in PARTS if any(mark in where for mark in marks)), None)
        parts[part or "everything else in the worker"] += own
    parts["waiting for the stream"] = max(0.0, parts["waiting for the stream"] - idle_seconds)
    total = sum(parts.values())
    return {part: {"seconds": round(own, 2), "share": round(own / total, 2)} for part, own in parts.items()}


class Usage(threading.Thread):
    """Reads the CPU of the worker's process and of the two containers every two seconds or so.

    ワーカーのプロセスと2つのコンテナの CPU を、約2秒ごとに読む。
    """

    def __init__(self, pid: int) -> None:
        """Remember the worker's process; nothing is read yet. / ワーカーのプロセスを覚える。"""
        super().__init__(daemon=True)
        self.pid = pid
        self.samples: list[dict] = []
        self._stop_asked = threading.Event()

    def run(self) -> None:
        """Read until asked to stop. A reading that fails is left out.

        止めるよう言われるまで読む。読めなかった回は、飛ばす。
        """
        while not self._stop_asked.is_set():
            with contextlib.suppress(Exception):
                shown = docker("stats", "--no-stream", "--format", "{{.Name}} {{.CPUPerc}}")
                reading = {
                    name.split("-")[1]: float(percent.rstrip("%"))
                    for name, percent in (line.split() for line in shown.splitlines())
                    if name.startswith("riskcopilot-")
                }
                ps = subprocess.run(  # noqa: S603 - fixed arguments, our own process ID
                    ["ps", "-o", "%cpu=", "-p", str(self.pid)],  # noqa: S607
                    capture_output=True,
                    text=True,
                    check=False,
                )
                if ps.stdout.strip():
                    reading["worker"] = float(ps.stdout.strip())
                self.samples.append(reading)
            self._stop_asked.wait(0.5)

    def stop(self) -> dict:
        """Stop and return, for each part, the median and the highest CPU in percent of one core.

        止めて、部品ごとに、CPU の中央値と最大値（1コアに対する %）を返す。
        """
        self._stop_asked.set()
        self.join(10)
        summary = {}
        for part in ("worker", "postgres", "redpanda"):
            values = sorted(sample[part] for sample in self.samples if part in sample)
            if values:
                summary[part] = {"median": values[len(values) // 2], "highest": values[-1]}
        return summary


def percentile(ordered: list[float], share: float) -> float:
    """The value below which `share` of an ordered list lies (nearest rank).

    並べ替えた列の、下から `share` の位置にある値（nearest rank）。
    """
    return ordered[min(len(ordered) - 1, max(0, round(share * len(ordered)) - 1))]


def delays_of(out: Path, began: float, seconds: int) -> tuple[dict, list, dict]:
    """Read the worker's file. Out: the summary of all delays, P95 in each second, the worker's counts.

    ワーカーのファイルを読む。出力: 全体の遅延のまとめ、1秒ごとの P95、ワーカーの件数。
    """
    delays, by_second, report = [], {}, {}
    for line in out.read_text().splitlines():
        if line.startswith("#"):
            report = json.loads(line[1:])
            continue
        if line.startswith("%"):
            report["where_the_time_went"] = json.loads(line[1:])
            continue
        at, delay = (float(part) for part in line.split(","))
        delays.append(delay)
        by_second.setdefault(int(at - began), []).append(delay)
    delays.sort()
    summary = {
        "measured": len(delays),
        "p50_ms": round(percentile(delays, 0.50)),
        "p95_ms": round(percentile(delays, 0.95)),
        "p99_ms": round(percentile(delays, 0.99)),
        "max_ms": round(delays[-1]),
    }
    each = [
        round(percentile(sorted(by_second[second]), 0.95)) if second in by_second else None
        for second in range(seconds)
    ]
    return summary, each, report


def scoring_run(
    settings: Settings,
    folder: Path,
    phases: list[tuple[float, float]],
    batch: int = 500,
    max_wait: float | None = None,
    backlog_first: int = 0,
    profile: bool = False,
) -> dict:
    """One load run on the scoring path, in a database and on a topic of its own.

    With `backlog_first`, that many events are put on the stream before the worker starts and the
    phases are skipped: the rate at which the worker clears them is what it can do at most.

    採点の経路への負荷を1回かける。専用のデータベースと、専用のトピックで。

    `backlog_first` を渡すと、ワーカーを起動する前にその数のイベントをストリームに置き、区間は使わない:
    ワーカーがそれを片づける速さが、ワーカーの出せる最大の速さである。
    """
    topic = f"transactions.load-{secrets.token_hex(3)}"
    ensure_topics(settings.kafka_bootstrap, [topic])
    out = Path(tempfile.mkstemp(suffix=".csv")[1])
    try:
        with scratch_database(settings) as database:
            replay = Replay(protected_events(folder, database), secrets.token_hex(2))
            due = [0.0] * backlog_first if backlog_first else due_times(phases)
            if backlog_first:
                waiting = send(settings, topic, replay, due)
            command = [
                sys.executable,
                "-m",
                "scripts.load_test",
                "--worker",
                topic,
                str(out),
                "--batch",
                str(batch),
            ]
            if max_wait is not None:
                command += ["--max-wait", str(max_wait)]
            if profile:
                command += ["--profile"]
            environment = {**os.environ, WORKER_DATABASE: database["app"]}
            process = subprocess.Popen(command, env=environment)  # noqa: S603 - this script, this interpreter
            usage = Usage(process.pid)
            usage.start()
            stored_at = []

            def watch() -> None:
                """Read the number of stored transactions four times a second until the worker ends.

                ワーカーが終わるまで、保存された取引の数を1秒に4回読む。
                """
                while process.poll() is None:
                    stored_at.append((time.time(), count(database["app"])))
                    time.sleep(0.25)

            watcher = threading.Thread(target=watch, daemon=True)
            watcher.start()
            if not backlog_first:
                time.sleep(3)  # the worker joins its group / ワーカーがグループに入るのを待つ
                waiting = send(settings, topic, replay, due)
            process.wait(timeout=900)
            watcher.join(5)
            used = usage.stop()
            after = counts(database["app"])
            size = count(database["app"], "SELECT pg_database_size(current_database())")
        return _scoring_result(
            waiting, phases, out, stored_at, used, after, size, batch, max_wait, backlog_first
        )
    finally:
        out.unlink(missing_ok=True)
        with contextlib.suppress(Exception):
            docker("exec", "riskcopilot-redpanda-1", "rpk", "topic", "delete", topic)


def _scoring_result(sent, phases, out, stored_at, used, after, size, batch, max_wait, backlog_first) -> dict:
    """Put one scoring run into the form of the evidence file.

    採点の負荷1回ぶんを、証拠ファイルの形にまとめる。
    """
    began = sent["began"]
    seconds = int(stored_at[-1][0] - began) + 1
    delays, p95_each, report = delays_of(out, began, seconds)
    stored_each, last = [], 0
    for second in range(seconds):
        stored = max((n for at, n in stored_at if at - began <= second + 1), default=last)
        stored_each.append(stored - last)
        last = stored
    sent_total, waiting_each, sent_so_far, stored_so_far = sent["sent"], [], 0, 0
    for second in range(seconds):
        each = sent["sent_each_second"]
        sent_so_far += each[second] if second < len(each) else 0
        stored_so_far += stored_each[second]
        waiting_each.append((sent_total if backlog_first else sent_so_far) - stored_so_far)
    busy = [n for n in stored_each if n > 0]
    result = {
        "phases": [{"seconds": seconds_, "events_a_second": rate} for seconds_, rate in phases],
        "worker": {
            "batch": batch,
            "max_wait_seconds": worker.MAX_WAIT if max_wait is None else (max_wait or None),
        },
        "sent": sent_total,
        "stored": after["transactions"],
        "scored": after["scores"],
        "lost": sent_total - after["transactions"],
        "stored_twice": report.get("duplicates", 0),
        "dead_letters": report.get("dead_letters", 0),
        "alerts": after["alerts"],
        "cases": after["cases"],
        "most_open_cases_of_one_customer": after["most_open_cases_of_one_customer"],
        "generator_latest_seconds": sent["generator_latest_seconds"],
        "stored_a_second_while_busy": round(sum(busy) / max(len(busy), 1)),
        "most_waiting": max(waiting_each),
        "cpu_percent_of_one_core": used,
        "database_megabytes": round(size / 1e6),
        "each_second": {"sent": sent["sent_each_second"], "stored": stored_each, "waiting": waiting_each},
    }
    if "where_the_time_went" in report:
        result["where_the_time_went"] = report["where_the_time_went"]
    if backlog_first:
        first = next(i for i, n in enumerate(stored_each) if n > 0)
        done = next(i for i, n in enumerate(waiting_each) if n <= 0)
        result["cleared_a_second"] = round(sent_total / max(done - first + 1, 1))
    else:
        result["delay"] = delays
        result["each_second"]["p95_delay_ms"] = p95_each
    return result


def full_database(folder: Path, database: dict, people: int) -> str:
    """Fill a scratch database with the whole small dataset, scored and correlated, and with load users.

    Out: the password of the load users, generated here and kept only in memory.

    使い捨てのデータベースに、小さいデータセットの全体を入れる。採点と相関も済ませ、負荷用の利用者を作る。

    出力: 負荷用の利用者のパスワード。ここで生成し、メモリの中にだけ置く。
    """
    broker = InMemoryBroker()
    tokenizer = Tokenizer(TOKEN_KEY)
    password = secrets.token_urlsafe(18)
    with psycopg.connect(database["owner"]) as owner:
        for source in runner.SOURCES:
            runner.ingest_source(owner, source, folder, tokenizer, VAULT_KEY, None, broker.producer())
        owner.commit()
        with psycopg.connect(database["app"]) as app:
            state, _ = rebuild_state(app)
            app.rollback()
            worker.run(
                broker.consumer(TRANSACTIONS_TOPIC, worker.GROUP), broker.producer(), app, until_idle=0,
                poll_seconds=0, scorer=Scorer(LinearModel.load(), state), after_alerts=correlate,
            )  # fmt: skip
            seed_demo_users(app)
            access = Access(database["app"])
            for number in range(people):
                user_id = f"u-load-{number:03d}"
                create_user(app, access, "u-admin-1", user_id, f"Load user {number}")
                grant_role(app, access, "u-admin-1", user_id, ANALYST)
            app.commit()
        sync_chunks(owner)
        for number in range(people):
            set_password(owner, f"u-load-{number:03d}", password)
        owner.commit()
    return password


class SlowModel:
    """The stand-in model for the load test: it waits as long as the real one took, then answers.

    The waits are drawn from the seconds the real model needed for whole answers. With nothing in
    hand it asks for a tool, then answers, half the time each. When the copilot has already run the
    tools (ADR 0041), it answers at once and waits the whole time. The answer itself is one fixed
    sentence: what is measured with it is our side of the path, not the model.

    負荷テスト用の代役のモデル: 本物がかかった時間だけ待ってから答える。

    待つ時間は、本物のモデルが答え全体にかかった秒数から選ぶ。手元に何もなければ、道具を頼んでから答え、
    それぞれ半分ずつ待つ。コパイロットが先に道具を動かしていれば（ADR 0041）、すぐ答え、全部の時間を待つ。
    答えそのものは、決まった1文:
    これで測るのは、経路のうち私たちの側であって、モデルではない。
    """

    def __init__(self, whole_answers: list[float]) -> None:
        """Remember the real model's seconds. / 本物のモデルの秒数を覚える。"""
        self.whole_answers = whole_answers
        self.calls = 0

    def __call__(self, items: list, shape: type) -> object:
        """Wait, then ask for the tool or give the answer. / 待ってから、道具を頼むか、答える。"""
        self.calls += 1
        whole = random.choice(self.whole_answers)  # noqa: S311 - a waiting time, not a secret
        if not any("result" in item for item in items):
            time.sleep(whole / 2)
            return [ToolCall("call-deadlines", "deadlines_at_risk", {})]
        asked_before = any(item.get("result") == "call-deadlines" for item in items)
        time.sleep(whole / 2 if asked_before else whole)
        return Reply.model_validate(
            {
                "statements": [
                    {"text": "This is the stand-in model's answer for the load test.", "sources": []}
                ]
            }
        )


@contextlib.contextmanager
def served(services: Services, port: int) -> Iterator[None]:
    """The API on a local port, in a thread of this process, for as long as the block runs.

    このブロックのあいだ、API を、このプロセスのスレッドで、ローカルのポートに出す。
    """
    server = uvicorn.Server(
        uvicorn.Config(create_app(services), host="127.0.0.1", port=port, log_level="warning")
    )
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    for _ in range(100):
        if server.started:
            break
        time.sleep(0.1)
    try:
        yield
    finally:
        server.should_exit = True
        thread.join(10)
        services.close()


def real_answers(port: int, password: str, people: int, questions: int) -> dict:
    """A few people ask the real model a few questions each. Out: the seconds of every answer.

    数人が、本物のモデルに数問ずつ尋ねる。出力: 答えごとの秒数。
    """
    taken, failed, lock = [], [], threading.Lock()

    def person(number: int) -> None:
        """Log in and ask, one question after the other. / ログインし、1問ずつ尋ねる。"""
        with httpx.Client(base_url=f"http://127.0.0.1:{port}", headers=HEADERS, timeout=90) as client:
            client.post("/api/login", json={"user_id": f"u-load-{number:03d}", "password": password})
            for asked in range(questions):
                started = time.monotonic()
                answer = client.post(
                    "/api/chat", json={"message": QUESTIONS[(number + asked) % len(QUESTIONS)]}
                )
                seconds = time.monotonic() - started
                with lock:
                    if answer.status_code == 200 and answer.json().get("status") == "answered":
                        taken.append(round(seconds, 2))
                    else:
                        failed.append(answer.status_code)

    threads = [threading.Thread(target=person, args=(number,)) for number in range(people)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(600)
    taken.sort()
    result = {
        "people": people,
        "questions_each": questions,
        "answered": len(taken),
        "not_answered": len(failed),
    }
    if taken:
        result |= {
            "p50_seconds": percentile(taken, 0.50),
            "p95_seconds": percentile(taken, 0.95),
            "slowest_seconds": taken[-1],
            "every_answer_seconds": taken,
        }
    return result


def locust(port: int, password: str, people: int, seconds: int) -> dict:
    """Run the Locust scenario against the served API. Out: the numbers of each kind of request.

    出している API に、Locust の筋書きを当てる。出力: リクエストの種類ごとの数字。
    """
    with tempfile.TemporaryDirectory() as temporary:
        prefix = Path(temporary) / "chat"
        command = [
            "uvx", f"locust@{LOCUST_VERSION}", "-f", str(ROOT / "scripts" / "load_chat.py"), "--headless",
            "-u", str(people), "-r", "10", "-t", f"{seconds}s", "--host", f"http://127.0.0.1:{port}",
            "--csv", str(prefix), "--only-summary", "--stop-timeout", "30",
        ]  # fmt: skip
        environment = {
            **os.environ,
            "LOAD_PASSWORD": password,
            "LOAD_USERS": str(people),
            "LOAD_CONSOLE_HEADER": CONSOLE_HEADER,
        }
        subprocess.run(command, env=environment, capture_output=True, check=False, timeout=seconds + 120)  # noqa: S603
        with (prefix.parent / "chat_stats.csv").open() as file:
            rows = list(csv.DictReader(file))
        with (prefix.parent / "chat_stats_history.csv").open() as file:
            history = [row for row in csv.DictReader(file) if row["Name"] == "Aggregated"]
    result = {}
    for row in rows:
        name = "all requests" if row["Name"] == "Aggregated" else row["Name"]
        result[name] = {
            "requests": int(row["Request Count"]),
            "failed": int(row["Failure Count"]),
            "a_second": round(float(row["Requests/s"]), 1),
            "p50_ms": int(row["50%"]),
            "p95_ms": int(row["95%"]),
            "p99_ms": int(row["99%"]),
        }
    result["each_second"] = {
        "people": [int(row["User Count"]) for row in history],
        "requests_a_second": [round(float(row["Requests/s"]), 1) for row in history],
        "p95_ms": [int(row["95%"]) if row["95%"] not in ("", "N/A") else None for row in history],
    }
    return result


def chat_run(
    settings: Settings, folder: Path, people: int, seconds: int, pool: int | None, real: dict
) -> dict:
    """The copilot under `people` at once, with the stand-in model that waits like the real one.

    `people` 人が同時に使うコパイロット。モデルは、本物と同じだけ待つ代役。
    """
    with scratch_database(settings) as database:
        password = full_database(folder, database, people)
        model = SlowModel(real["every_answer_seconds"])
        chosen = settings if pool is None else settings.model_copy(update={"db_pool_max": pool})
        services = Services(
            settings=chosen,
            database=database["app"],
            retriever=Retriever(None, None),
            gateway=LlmGateway(FakeLlm(steps=model), "stand-in", keep_transcript=False),
        )
        with served(services, PORT):
            result = locust(PORT, password, people, seconds)
            waited = services.pool.get_stats()
    result["people"] = people
    result["seconds"] = seconds
    result["model_calls"] = model.calls
    result["database_connections"] = {
        "most_at_once": chosen.db_pool_max,
        "requests_for_a_connection": waited.get("requests_num", 0),
        "of_them_had_to_wait": waited.get("requests_queued", 0),
        "seconds_waited_in_all": round(waited.get("requests_wait_ms", 0) / 1000, 1),
    }
    return result


def real_run(settings: Settings, folder: Path, people: int, questions: int) -> dict:
    """A few people with the configured (real) model, on a scratch database of their own.

    設定された（本物の）モデルを使う数人。専用の使い捨てのデータベースで。
    """
    with scratch_database(settings) as database:
        password = full_database(folder, database, people)
        services = Services(settings=settings, database=database["app"], retriever=Retriever(None, None))
        with served(services, PORT):
            return {"model": settings.llm_model} | real_answers(PORT, password, people, questions)


def free_gigabytes() -> float:
    """Free space on the disk of the home folder. / ホームフォルダのディスクの空き。"""
    return shutil.disk_usage(Path.home()).free / 1e9


def machine() -> dict:
    """What the numbers were measured on. / 数字を測った機械。"""
    return {
        "processor": platform.processor() or platform.machine(),
        "cores": os.cpu_count(),
        "system": f"{platform.system()} {platform.release()}",
        "everything_on_this_one_machine": True,
    }


def dataset(folder: Path) -> None:
    """Write the small dataset (stand-ins for the downloaded sources) into `folder`.

    小さいデータセット（ダウンロードする元データの代用つき）を `folder` に書く。
    """
    config = GenConfig.small()
    write(
        generate(config, synthetic_base(config.n_transactions * 2, config.seed)),
        config,
        folder,
        "synthetic-base",
    )


def main() -> int:
    """Run the chosen tests and write the evidence file.

    選んだ試験を実行し、証拠ファイルを書く。
    """
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--worker", nargs=2, metavar=("TOPIC", "OUT"), help=argparse.SUPPRESS)
    parser.add_argument("--batch", type=int, default=500)
    parser.add_argument(
        "--max-wait", type=float, default=None, help="seconds; 0 = no limit (as before the fix)"
    )
    parser.add_argument("--profile", action="store_true", help=argparse.SUPPRESS)
    parser.add_argument(
        "--only",
        choices=["before", "steady", "capacity", "profile", "burst", "real", "chat"],
        action="append",
    )
    parser.add_argument("--people", type=int, default=50)
    parser.add_argument("--chat-seconds", type=int, default=120)
    parser.add_argument("--pool", type=int, default=None, help="database connections of the API at most")
    parser.add_argument(
        "--real-answers", type=Path, help="reuse the real model's seconds from this result file"
    )
    parser.add_argument("--seconds", type=int, default=180, help="length of the steady test")
    parser.add_argument("--out", type=Path, default=EVIDENCE)
    arguments = parser.parse_args()
    if arguments.worker:
        topic, out = arguments.worker
        group = f"load-{secrets.token_hex(3)}"
        run_worker(topic, group, Path(out), 6.0, arguments.batch, arguments.max_wait, arguments.profile)
        return 0
    if free_gigabytes() < MIN_FREE_GB:
        print(f"only {free_gigabytes():.1f} GB free; {MIN_FREE_GB} GB are needed before a load test starts")
        return 1
    settings = get_settings()
    wanted = arguments.only or ["before", "steady", "capacity", "profile", "burst", "real", "chat"]
    result = {"measured_at": datetime.now(UTC).isoformat(timespec="seconds"), "machine": machine()}
    with tempfile.TemporaryDirectory() as temporary:
        folder = Path(temporary)
        dataset(folder)
        options = {"batch": arguments.batch, "max_wait": arguments.max_wait}
        if "before" in wanted:
            # The worker as it was before the load test: a commit at 500 messages or after a silent second.
            # 負荷テストの前のワーカー: 500 件たまったとき、または1秒静かだったときに確定する。
            before = scoring_run(settings, folder, [(60, STEADY_RATE)], batch=arguments.batch, max_wait=0)
            result["steady_before_the_fix"] = before
            print("before", json.dumps({k: v for k, v in before.items() if k != "each_second"}))
        if "steady" in wanted:
            result["steady"] = scoring_run(settings, folder, [(arguments.seconds, STEADY_RATE)], **options)
            print("steady", json.dumps({k: v for k, v in result["steady"].items() if k != "each_second"}))
        if "capacity" in wanted:
            result["capacity"] = scoring_run(settings, folder, [], backlog_first=20000, **options)
            print("capacity", json.dumps({k: v for k, v in result["capacity"].items() if k != "each_second"}))
        if "profile" in wanted:
            profiled = scoring_run(settings, folder, [], backlog_first=10000, profile=True, **options)
            result["where_the_worker_spends_its_time"] = {
                "note": "one life of the worker on 10,000 waiting events, under the profiler (slower)",
                "cleared_a_second_under_the_profiler": profiled["cleared_a_second"],
                "parts": profiled["where_the_time_went"],
            }
            print("profile", json.dumps(result["where_the_worker_spends_its_time"]))
        if "burst" in wanted:
            top = round(1.5 * result.get("capacity", {}).get("cleared_a_second", 1000), -1)
            phases = [(30, STEADY_RATE), (30, top), (60, STEADY_RATE)]
            result["burst"] = scoring_run(settings, folder, phases, **options)
            print("burst", json.dumps({k: v for k, v in result["burst"].items() if k != "each_second"}))
        if "real" in wanted:
            result["copilot_with_the_real_model"] = real_run(settings, folder, 5, 4)
            shown = {k: v for k, v in result["copilot_with_the_real_model"].items()}
            print("real", json.dumps(shown))
        if "chat" in wanted:
            answers = result.get("copilot_with_the_real_model")
            answers = answers or json.loads(arguments.real_answers.read_text())["copilot_with_the_real_model"]
            # As it was before the load test: eight database connections for the API.
            # 負荷テストの前の形: API のデータベースの接続は8本。
            before = chat_run(settings, folder, arguments.people, arguments.chat_seconds, 8, answers)
            result["copilot_with_people_at_once_before_the_fix"] = before
            print("chat before", json.dumps({k: v for k, v in before.items() if k != "each_second"}))
            chat = chat_run(
                settings, folder, arguments.people, arguments.chat_seconds, arguments.pool, answers
            )
            result["copilot_with_people_at_once"] = chat
            print("chat", json.dumps({k: v for k, v in chat.items() if k != "each_second"}))
    arguments.out.write_text(json.dumps(result, indent=2) + "\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
