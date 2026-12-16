"""Start, check and stop everything a demonstration on one machine needs, with one command each.

    uv run python -m scripts.demo up      # or: make demo-up
    uv run python -m scripts.demo check   # or: make demo-check
    uv run python -m scripts.demo down    # or: make demo-down

A demonstration needs five containers and four processes in the right order: PostgreSQL, Redpanda,
Qdrant, Prometheus and Grafana, then the API with the console, a scoring worker that keeps running,
the intake and the dispute agent. Typed by hand in front of people that is nine commands and an order
to remember.

`up` starts what is not running yet, brings the database up to date, waits until everything
answers, and prints the addresses to open. `check` asks each part whether it is ready and
whether the data a demonstration shows is there; it changes nothing. `down` stops the four
processes; the containers and their data stay (`make down` stops those).

It starts no data loading: the dataset is ingested once with the steps of the README.
The processes write their logs to .cache/demo/, which is not committed.

1台の機械でのデモに要るものを、起動・確認・停止する。それぞれ、コマンド1つで。

デモには、5つのコンテナと4つのプロセスが、正しい順番で要る: PostgreSQL、Redpanda、Qdrant、Prometheus、
Grafana。次に、コンソールつきの API、動き続ける採点の worker、intake、dispute のエージェント。人前で手で
打つと、コマンドは9つで、順番も覚えていなければならない。

`up` は、まだ動いていないものを起動し、データベースを最新にし、全部が応えるまで待ち、開くアドレスを表示する。
`check` は、それぞれの部品に、準備ができているか、デモで見せるデータがあるかを尋ねる。何も変えない。
`down` は、4つのプロセスを止める。コンテナとそのデータは残す（止めるのは `make down`）。

データの読み込みは始めない: データセットは、README の手順で1回だけ取り込む。
プロセスのログは .cache/demo/ に書く。ここは commit しない。
"""

import argparse
import json
import os
import signal
import subprocess
import sys
import time
import urllib.error
import urllib.request
from collections.abc import Callable
from pathlib import Path

import psycopg

from riskcopilot.config import Settings, get_settings
from riskcopilot.db.connection import owner_conninfo
from riskcopilot.db.migrate import MIGRATIONS

ROOT = Path(__file__).resolve().parent.parent
STATE = ROOT / ".cache" / "demo"
CONTAINERS = ("postgres", "redpanda", "qdrant", "prometheus", "grafana")
API, PROMETHEUS, GRAFANA = "http://127.0.0.1:8000", "http://127.0.0.1:9090", "http://127.0.0.1:3000"
# The processes: name, the port its own numbers are served on, and the command. The intake reads
# what merchants and analysts upload; the dispute agent answers the fraud side over A2A (ADR 0039).
# プロセス: 名前、自分の数字を出すポート、コマンド。intake は、加盟店とアナリストが上げたものを読む。
# dispute のエージェントは、不正の側に A2A で答える（ADR 0039）。
PROCESSES = (
    ("api", 9101, ("uv", "run", "uvicorn", "riskcopilot.api.main:app", "--port", "8000")),
    ("worker", 9102, ("uv", "run", "python", "-m", "riskcopilot.worker")),
    ("intake", 9103, ("uv", "run", "python", "-m", "riskcopilot.ingestion.intake", "--watch", "2")),
    (
        "dispute-agent",
        9104,
        ("uv", "run", "uvicorn", "riskcopilot.agents.dispute_agent:create_app", "--factory")
        + ("--port", "8010"),
    ),
)
ADDRESSES = (
    ("Console", f"{API}/", "log in as u-analyst-1 with DEMO_USER_PASSWORD from .env"),
    ("Grafana", f"{GRAFANA}/", "log in as admin with GRAFANA_ADMIN_PASSWORD from .env"),
    ("Prometheus", f"{PROMETHEUS}/targets", "no login; this machine only"),
)


def fetch(url: str, timeout: float = 3.0) -> tuple[int, str]:
    """GET an address on this machine. Out: (status, body); status 0 when nothing answered.

    この機械のアドレスを GET する。出力:（状態, 本文）。何も応えなければ、状態は 0。
    """
    try:
        with urllib.request.urlopen(url, timeout=timeout) as answer:  # noqa: S310 - fixed local addresses
            return answer.status, answer.read().decode("utf-8", "replace")
    except urllib.error.HTTPError as error:
        return error.code, ""
    except (OSError, ValueError):
        return 0, ""


def running(name: str) -> int | None:
    """The process ID of a process this script started and that is still alive, or None.

    このスクリプトが起動して、まだ生きているプロセスの ID。なければ None。
    """
    path = STATE / f"{name}.pid"
    if not path.exists():
        return None
    try:
        pid = int(path.read_text().strip())
        os.kill(pid, 0)
    except (ValueError, ProcessLookupError, PermissionError):
        path.unlink(missing_ok=True)
        return None
    return pid


def collected(job: str) -> bool:
    """Whether Prometheus reports a job as up.

    Prometheus が、そのジョブを「動いている」と報告しているか。
    """
    status, body = fetch(f"{PROMETHEUS}/api/v1/query?query=max(up%7Bjob%3D%22{job}%22%7D)")
    if status != 200:
        return False
    result = json.loads(body)["data"]["result"]
    return bool(result) and result[0]["value"][1] == "1"


def data_checks(settings: Settings) -> list[tuple[str, bool, str]]:
    """What a demonstration shows, counted in the database: (what, ready, detail) for each.

    デモで見せるものを、データベースで数える: それぞれ（何を、準備ができているか、詳細）。
    """
    questions = (
        (
            "Transactions are stored and scored",
            "SELECT count(*) FROM transactions t JOIN scores s USING (txn_id)",
        ),
        ("Alerts and open cases exist", "SELECT count(*) FROM cases WHERE status = 'open'"),
        (
            "Cases are closed with an outcome (false positive rate)",
            "SELECT count(*) FROM cases WHERE status = 'closed'",
        ),
        ("Disputes with deadlines exist", "SELECT count(*) FROM disputes WHERE status = 'open'"),
        ("Documents are indexed for search", "SELECT count(*) FROM chunks"),
        ("Demo users can log in", "SELECT count(*) FROM users WHERE password_hash IS NOT NULL AND active"),
    )
    try:
        with psycopg.connect(owner_conninfo(settings), connect_timeout=3) as connection:
            found = []
            for what, query in questions:
                count = connection.execute(query).fetchone()[0]
                found.append((what, count > 0, f"{count:,}"))
            applied = connection.execute("SELECT count(*) FROM schema_migrations").fetchone()[0]
            files = len(list(MIGRATIONS.glob("*.sql")))
            found.append(
                ("The database is at the newest migration", applied == files, f"{applied} of {files}")
            )
            return found
    except (psycopg.Error, RuntimeError) as error:
        return [("The database answers", False, type(error).__name__)]


def checks(settings: Settings) -> list[tuple[str, bool, str]]:
    """Ask every part whether it is ready. Out: (what, ready, detail) for each; nothing is changed.

    すべての部品に、準備ができているかを尋ねる。出力: それぞれ（何を、準備ができているか、詳細）。
    何も変えない。
    """
    health_status, health = fetch(f"{API}/health")
    release = json.loads(health).get("release") if health_status == 200 else None
    found = [
        (
            "The API answers",
            health_status == 200,
            f"release {release or 'not checked (no manifest on this machine)'}",
        ),
        ("The console is served", fetch(f"{API}/")[0] == 200, API),
        ("Prometheus answers", fetch(f"{PROMETHEUS}/-/ready")[0] == 200, PROMETHEUS),
        ("Prometheus collects the API", collected("api"), "port 9101"),
        ("Prometheus collects the worker", collected("worker"), "port 9102"),
        ("Prometheus collects the broker", collected("redpanda"), "events waiting"),
        ("Grafana answers", fetch(f"{GRAFANA}/api/health")[0] == 200, GRAFANA),
        (
            "The search database answers",
            fetch(f"{settings.qdrant_url}/readyz")[0] == 200,
            settings.qdrant_url,
        ),
    ]
    found += data_checks(settings)
    with_model = settings.openai_api_key is not None
    found.append(
        (
            "The copilot has a model",
            with_model,
            "answers with the model" if with_model else "degraded answers only",
        )
    )
    return found


def report(found: list[tuple[str, bool, str]]) -> int:
    """Print the checks, the ones that are not ready marked. Out: 0 when all are ready, else 1.

    検査の結果を表示する。準備ができていないものには、印を付ける。出力: 全部できていれば 0、そうでなければ 1。
    """
    for what, ready, detail in found:
        print(f"  {'ok ' if ready else 'NOT'}  {what:<55} {detail}")
    missing = [what for what, ready, _ in found if not ready]
    print(
        f"\n{len(found) - len(missing)} of {len(found)} ready"
        + (f"; not ready: {'; '.join(missing)}" if missing else "")
    )
    return 1 if missing else 0


def wait_for(what: str, ready: Callable[[], bool], seconds: float = 60.0) -> bool:
    """Wait until something is ready, at most `seconds`.

    何かの準備ができるまで待つ。長くても `seconds` 秒。
    """
    until = time.monotonic() + seconds
    while time.monotonic() < until:
        if ready():
            return True
        time.sleep(1)
    print(f"  still not ready after {seconds:.0f} s: {what}")
    return False


def up() -> int:
    """Start what is not running, wait until it answers, check, and print the addresses to open.

    動いていないものを起動し、応えるまで待ち、確認し、開くアドレスを表示する。
    """
    STATE.mkdir(parents=True, exist_ok=True)
    print("Starting the containers (PostgreSQL, Redpanda, Qdrant, Prometheus, Grafana) ...")
    command = ("docker", "compose", "--profile", "monitoring", "up", "-d", *CONTAINERS, "--wait")
    if subprocess.run(command, cwd=ROOT, check=False).returncode != 0:  # noqa: S603 - fixed command
        print("The containers did not start. Is Docker running? Was `make setup` run?")
        return 1
    print("Bringing the database up to date ...")
    migrate = ("uv", "run", "python", "-m", "riskcopilot.db.migrate")
    if subprocess.run(migrate, cwd=ROOT, check=False).returncode != 0:  # noqa: S603 - fixed command
        return 1
    for name, port, command in PROCESSES:
        if running(name):
            print(f"The {name} is already running.")
            continue
        log = open(STATE / f"{name}.log", "ab")  # noqa: SIM115 - the process keeps the file open
        process = subprocess.Popen(  # noqa: S603 - fixed command
            command,
            cwd=ROOT,
            env=os.environ | {"METRICS_PORT": str(port)},
            stdout=log,
            stderr=subprocess.STDOUT,
            start_new_session=True,
        )
        (STATE / f"{name}.pid").write_text(str(process.pid))
        print(f"Started the {name} (log: .cache/demo/{name}.log).")
    wait_for("the API", lambda: fetch(f"{API}/health")[0] == 200)
    wait_for("Prometheus seeing the API and the worker", lambda: collected("api") and collected("worker"), 45)
    print("\nChecks:")
    outcome = report(checks(get_settings()))
    print("\nOpen:")
    for name, address, how in ADDRESSES:
        print(f"  {name:<11} {address:<32} {how}")
    print("\nStop the processes with `make demo-down`; the containers with `make down`.")
    return outcome


def down() -> int:
    """Stop the two processes this script started; a worker finishes its batch and leaves its group.

    このスクリプトが起動した2つのプロセスを止める。worker は、まとまりを終えて、グループを抜ける。
    """
    for name, _, _ in PROCESSES:
        pid = running(name)
        if pid is None:
            print(f"The {name} is not running.")
            continue
        os.killpg(pid, signal.SIGTERM)
        (STATE / f"{name}.pid").unlink(missing_ok=True)
        print(f"Stopped the {name}.")
    print("The containers keep running, with their data. `make down` stops them.")
    return 0


def main() -> int:
    """Command-line entry point. / コマンドラインの入口。"""
    parser = argparse.ArgumentParser(description="Start, check or stop what a demonstration needs.")
    parser.add_argument("what", choices=("up", "check", "down"))
    what = parser.parse_args().what
    if what == "up":
        return up()
    if what == "down":
        return down()
    return report(checks(get_settings()))


if __name__ == "__main__":
    sys.exit(main())
