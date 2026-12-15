"""The bad-release drill: a release that passed every gate goes wrong on a sale day and is rolled back.

    uv run python -m scripts.release_drill --good <commit> --bad <commit>     (or `make drill-release`)

What happens, on a throwaway database and topic:

1. The good release scores ordinary traffic and the beginning of a sale day.
2. The bad release is deployed: the same worker entry point, started from the bad commit's own
   code with the manifest that the pipeline built for it. (Before that, the bad code is started
   once with the good release's manifest: it must refuse to start.)
3. The health check of the release that scores now is asked every second until it says "unhealthy".
4. Roll back: the bad worker is stopped and the good release's code is started with its manifest.
5. What the bad release scored is found by the rules version in the scores, and computed again
   by the good release's own code.
6. Verify: the scores, alerts and cases must equal those of a second database in which the same
   traffic was scored by the good release alone, transaction by transaction.

A "release" here is a commit's code with the manifest the pipeline built for it after every gate
passed; the worker checks itself against the manifest when it starts. In production the code
would come as the image of that manifest. Here it is a folder with the commit's files, run as a
process: the check at start is the same.

The result is docs/evidence/bad-release-drill.json. Postmortem: docs/postmortems/. ADR 0029.

悪いリリースの訓練: すべてのゲートを通ったリリースが、セール日に誤る。見つけ、戻し、直す。

使い捨てのデータベースとトピックの上で、次のことが起きる:

1. 正常なリリースが、ふだんの取引と、セール日の始まりを採点する。
2. 悪いリリースを配布する: 同じワーカーの入口を、悪い commit 自身のコードと、パイプラインがそのために作った
   一覧（manifest）で起動する。（その前に、悪いコードを、正常なリリースの一覧で1回起動してみる:
   起動を拒否しなければならない。）
3. 「いま採点しているリリース」の健康の検査を、「異常」と言うまで毎秒尋ねる。
4. 戻す: 悪いワーカーを止め、正常なリリースのコードを、その一覧で起動する。
5. 悪いリリースが採点したものを、スコアに入っているルールの版で探し、正常なリリース自身のコードで計算し直す。
6. 確認: スコア・アラート・ケースが、同じ取引を正常なリリースだけで採点した2つめのデータベースと、
   取引1件ずつ一致しなければならない。

ここでの「リリース」は、ある commit のコードと、すべてのゲートを通ったあとにパイプラインがそのために作った
一覧の組。ワーカーは、起動のときに自分を一覧と比べる。本番では、コードはその一覧のイメージとして届く。
ここでは、commit のファイルを置いたフォルダで、プロセスとして動かす: 起動のときの照合は同じ。

結果は docs/evidence/bad-release-drill.json。postmortem は docs/postmortems/。ADR 0029。
"""

from __future__ import annotations

import argparse
import contextlib
import io
import json
import os
import random
import secrets
import signal
import subprocess
import sys
import tempfile
import time
import zipfile
from datetime import UTC, datetime, timedelta
from pathlib import Path

import psycopg
from psycopg.conninfo import conninfo_to_dict

from datagen.sale_day import sale_day
from riskcopilot.config import Settings, get_settings
from riskcopilot.monitoring import releases
from riskcopilot.stream.kafka import KafkaProducer, ensure_topics
from scripts.failure_drills import count, docker, scratch_database
from scripts.load_test import dataset, protected_events
from training.fraud_model import read_labels

ROOT = Path(__file__).resolve().parent.parent
EVIDENCE = ROOT / "docs" / "evidence" / "bad-release-drill.json"
REPOSITORY = "za-i-se/fde-capstone"
# The rollback has to be done and verified within this many seconds (the brief: 15 minutes).
# 戻して確認するまでを、この秒数に収める（課題文: 15 分）。
LIMIT_SECONDS = 900
# Ordinary transactions that happen during the sale, beside the sale's own purchases.
# セールのあいだに起きる、ふだんの取引の数（セールの購入とは別に）。
ORDINARY_DURING_SALE = 1200
# A worker brings the rings up to date when its stream has been silent for a second; the drill
# waits this long after the last transaction before it stops a worker.
# ワーカーは、ストリームが1秒静かになると、不正グループを最新にする。訓練は、最後の取引のあと、
# この秒数だけ待ってからワーカーを止める。
IDLE_SECONDS = 3


def run(command: list[str], **options) -> subprocess.CompletedProcess:
    """Run a command with fixed arguments and return what it printed; a failure raises.

    引数の決まったコマンドを実行し、出力を返す。失敗すれば例外になる。
    """
    return subprocess.run(command, capture_output=True, check=True, timeout=300, **options)  # noqa: S603


def code_of(commit: str, folder: Path) -> str:
    """Put the files of a commit into `folder` and return the commit's full hash.

    The working copy is not touched and no branch is switched: the files come out of the
    repository's history.

    commit のファイルを `folder` に置き、その commit の完全なハッシュを返す。

    作業中のファイルには触れず、ブランチも切り替えない: ファイルは、リポジトリの履歴から取り出す。
    """
    full = run(["git", "rev-parse", f"{commit}^{{commit}}"], cwd=ROOT, text=True).stdout.strip()  # noqa: S607
    packed = run(["git", "archive", "--format=tar", full], cwd=ROOT).stdout  # noqa: S607
    folder.mkdir(parents=True)
    run(["tar", "-x", "-C", str(folder)], input=packed)  # noqa: S607
    return full


def manifest_of(commit: str, folder: Path, local: bool) -> tuple[Path, dict]:
    """The manifest the pipeline built for a commit, saved next to its code. Out: (the file, its content).

    It is the artifact `release-<commit>` of the run that passed every gate. With `local`, for
    trying the drill before the pipeline has run, the commit's own code writes a manifest that
    names no gates.

    パイプラインが commit のために作った一覧を、そのコードの隣に保存する。出力:（ファイル、その中身）。

    すべてのゲートを通った実行の成果物 `release-<commit>` がそれである。`local` を付けると（パイプラインが
    動く前に訓練を試すため）、commit 自身のコードが、ゲートの記載のない一覧を書く。
    """
    out = folder.parent / f"{folder.name}-manifest.json"
    if local:
        command = [
            sys.executable,
            "-m",
            "riskcopilot.release",
            "build",
            "--commit",
            commit,
            "--out",
            str(out),
        ]
        run(command, cwd=folder, env=environment_of(folder, {}))
    else:
        found = run(
            [
                "gh",
                "api",
                f"repos/{REPOSITORY}/actions/artifacts?name=release-{commit}",
                "--jq",
                ".artifacts[0].id",
            ],  # noqa: S607
            text=True,
        ).stdout.strip()
        if not found or found == "null":
            raise RuntimeError(f"the pipeline has built no release for {commit[:7]}")
        packed = run(["gh", "api", f"repos/{REPOSITORY}/actions/artifacts/{found}/zip"]).stdout  # noqa: S607
        with zipfile.ZipFile(io.BytesIO(packed)) as archive:
            out.write_bytes(archive.read("release-manifest.json"))
    return out, json.loads(out.read_text())


def environment_of(folder: Path, more: dict[str, str]) -> dict[str, str]:
    """The environment for a process that runs a commit's code from `folder`.

    Python finds the application in the folder before the one installed for this checkout.

    `folder` にある commit のコードを動かすプロセスのための環境変数。

    Python は、このチェックアウト用にインストールされたものより先に、フォルダの中のアプリを見つける。
    """
    return {**os.environ, "PYTHONPATH": f"{folder / 'src'}{os.pathsep}{folder}", **more}


class Worker:
    """The scoring worker of one release: the commit's own entry point, with the release's manifest.

    あるリリースの採点ワーカー: commit 自身の入口を、そのリリースの一覧と一緒に動かす。
    """

    def __init__(self, folder: Path, manifest: Path, database: dict, topic: str) -> None:
        """Remember where the code is and what it works on; nothing is started yet.

        コードの場所と、相手にするものを覚える。まだ何も起動しない。
        """
        app = conninfo_to_dict(database["app"])
        self.folder = folder
        self.log = Path(tempfile.mkstemp(suffix=".log")[1])
        self.environment = environment_of(
            folder,
            {
                "POSTGRES_DB": app["dbname"],
                "APP_DB_USER": app["user"],
                "APP_DB_PASSWORD": app["password"],
                "TRANSACTIONS_TOPIC": topic,
                "RELEASE_MANIFEST": str(manifest),
            },
        )
        self.process: subprocess.Popen | None = None

    def start(self, wait: float = 60.0) -> float:
        """Start the worker and wait until it has checked its release and rebuilt its history.

        Out: the seconds that took. Raises RuntimeError with the worker's last line when it ends
        instead (a worker that is not the release of its manifest refuses to start).

        ワーカーを起動し、リリースの照合と履歴の作り直しが終わるまで待つ。

        出力: かかった秒数。ワーカーが代わりに終了したときは、最後の行を付けて RuntimeError を出す
        （一覧のリリースと違うワーカーは、起動を拒否する）。
        """
        began = time.monotonic()
        with self.log.open("w") as log:
            self.process = subprocess.Popen(  # noqa: S603 - this interpreter, a commit of this repository
                [sys.executable, "-m", "riskcopilot.worker"],
                cwd=self.folder,
                env=self.environment,
                stderr=log,
            )
        while time.monotonic() - began < wait:
            if "history rebuilt" in self.log.read_text():
                return round(time.monotonic() - began, 1)
            if self.process.poll() is not None:
                lines = self.log.read_text().strip().splitlines()
                raise RuntimeError(lines[-1] if lines else "the worker ended without a word")
            time.sleep(0.1)
        raise RuntimeError("the worker did not come up in time")

    def said(self) -> list[str]:
        """What the worker logged at its start (the release and the model). / 起動のときのログ。"""
        return [line for line in self.log.read_text().splitlines() if line.startswith(("release ", "model "))]

    def stop(self) -> None:
        """Interrupt the worker, so that it leaves its consumer group, and remove its log.

        The interrupt ends the worker through its own clean-up, which closes the consumer. Then
        the next worker gets the partition at once. A worker that is simply killed is still
        counted as a member of the group until the broker gives up on it, 45 seconds later
        (measured in the first run of this drill), and the next worker reads nothing until then.
        Work that was not committed is delivered again to the next worker, which skips what is stored.

        ワーカーに割り込みを送り、consumer のグループから抜けさせてから、ログを消す。

        割り込みは、ワーカー自身の後片づけを通ってワーカーを終わらせる。後片づけは consumer を閉じる。
        すると、次のワーカーがすぐに partition を受け取る。単に kill されたワーカーは、ブローカーがあきらめる
        まで（45 秒後。この訓練の最初の実行で測った）グループの一員として数えられ、次のワーカーは、
        それまで何も読めない。
        確定していなかった仕事は、次のワーカーにもう一度届く。次のワーカーは、保存済みのものを飛ばす。
        """
        if self.process and self.process.poll() is None:
            self.process.send_signal(signal.SIGINT)
            with contextlib.suppress(subprocess.TimeoutExpired):
                self.process.wait(15)
            if self.process.poll() is None:
                self.process.kill()
        self.log.unlink(missing_ok=True)


def remove_topics(topics: list[str]) -> None:
    """Delete the drill's topics and their dead-letter topics; a failure is not an error of the drill.

    訓練のトピックと、その dead-letter のトピックを消す。失敗しても、訓練のエラーにはしない。
    """
    for topic in topics:
        with contextlib.suppress(Exception):
            docker("exec", "riskcopilot-redpanda-1", "rpk", "topic", "delete", topic, f"{topic}.dead-letters")


def traffic(folder: Path, database: dict) -> tuple[list[dict], list[dict], set[str]]:
    """The ordinary days and the sale day, each in time order, and the IDs of the fraud in both.

    The sale day holds the sale's purchases (two for each of 400 good customers) and 1,200
    ordinary transactions of the dataset moved into the sale's hours under new IDs, the
    fraudulent ones among them included: after the repair their alerts must still be there.

    ふだんの日とセール日（それぞれ時刻の順）と、両方に含まれる不正の ID。

    セール日には、セールの購入（正常な顧客 400 人が2件ずつ）と、データセットのふだんの取引 1,200 件を、
    新しい ID でセールの時間帯に移したものが入る。不正な取引も含む: 直したあとも、そのアラートは
    残っていなければならない。
    """
    ordinary = sorted(
        (kept["event"] for kept in protected_events(folder, database)),
        key=lambda event: (event["occurred_at"], event["txn_id"]),
    )
    fraud = {
        txn_id
        for txn_id, label in read_labels(folder / "labels" / "transactions_labels.csv").items()
        if label["gt_fraud"] == "1"
    }
    start = datetime.fromisoformat(ordinary[-1]["occurred_at"]) + timedelta(hours=6)
    chooser = random.Random(11)  # noqa: S311 - test data, not a secret
    moved = []
    for number, event in enumerate(chooser.sample(ordinary, ORDINARY_DURING_SALE)):
        at = start + timedelta(seconds=chooser.randint(0, 5 * 3600))
        moved.append(event | {"txn_id": f"N-{number:04d}", "occurred_at": at.isoformat(), "refund_of": None})
        if event["txn_id"] in fraud:
            fraud.add(f"N-{number:04d}")
    sale = sorted(
        sale_day(ordinary, fraud, start) + moved, key=lambda event: (event["occurred_at"], event["txn_id"])
    )
    return ordinary, sale, fraud


def send(settings: Settings, topic: str, events: list[dict], a_second: float) -> None:
    """Send events at a steady rate and wait until the broker has them all.

    イベントを一定の速さで送り、ブローカーが全部を受け取るまで待つ。
    """
    producer = KafkaProducer(settings.kafka_bootstrap)
    began = time.monotonic()
    for number, event in enumerate(events):
        wait = began + number / a_second - time.monotonic()
        if wait > 0:
            time.sleep(wait)
        producer.publish(topic, event["customer_ref"], json.dumps(event).encode())
    producer.flush()


def until_stored(database: dict, target: int, limit: float = 180.0) -> None:
    """Wait until `target` transactions are stored. / `target` 件の取引が保存されるまで待つ。"""
    deadline = time.monotonic() + limit
    while count(database["app"]) < target:
        if time.monotonic() > deadline:
            raise RuntimeError(f"only {count(database['app'])} of {target} transactions were stored in time")
        time.sleep(0.2)


def until_scored_by(database: dict, rules: str, since: datetime, limit: float = 120.0) -> None:
    """Wait until a transaction has been scored with these rules after `since`.

    `since` よりあとに、このルールで採点された取引が現れるまで待つ。
    """
    deadline = time.monotonic() + limit
    query = "SELECT count(*) FROM scores WHERE rules_version = %s AND scored_at > %s"
    while True:
        with psycopg.connect(database["app"]) as connection:
            if connection.execute(query, (rules, since)).fetchone()[0]:
                return
        if time.monotonic() > deadline:
            raise RuntimeError("the release that was rolled back to did not score anything in time")
        time.sleep(0.1)


def state_of(conninfo: str) -> dict:
    """The scores, alerts and cases of a database in a fixed order, without the IDs the database gives.

    データベースのスコア・アラート・ケースを、決まった順番で返す。データベースが振る ID は含めない。
    """
    with psycopg.connect(conninfo) as connection:
        return {
            "scores": connection.execute(
                "SELECT txn_id, band, round(score::numeric, 6)::text, reason_codes, model_version, "
                "rules_version "
                "FROM scores ORDER BY txn_id"
            ).fetchall(),
            "alerts": connection.execute(
                "SELECT a.txn_id, a.band, c.customer_ref FROM alerts a JOIN cases c USING (case_id) "
                "ORDER BY a.txn_id"
            ).fetchall(),
            "cases": connection.execute(
                "SELECT customer_ref, status, alerts, round(max_score::numeric, 6)::text, opened_at::text, "
                "last_alert_at::text FROM cases ORDER BY customer_ref"
            ).fetchall(),
            "rings": connection.execute(
                "SELECT status, customers, transactions, alerts, merchants, first_seen::text, "
                "last_seen::text "
                "FROM rings ORDER BY first_seen, last_seen, customers, transactions"
            ).fetchall(),
        }


def compared(live: dict, control: dict, fraud: set[str]) -> dict:
    """How the repaired database compares with the one the good release filled alone.

    直したデータベースを、正常なリリースだけで作ったデータベースと比べた結果。
    """
    alerted = {row[0] for row in live["alerts"]}
    return {
        "scores": {"rows": len(live["scores"]), "equal": live["scores"] == control["scores"]},
        "alerts": {"rows": len(live["alerts"]), "equal": live["alerts"] == control["alerts"]},
        "cases": {"rows": len(live["cases"]), "equal": live["cases"] == control["cases"]},
        "rings": {"rows": len(live["rings"]), "equal": live["rings"] == control["rings"]},
        "alerts_on_sale_purchases": sum(1 for txn_id in alerted if txn_id.startswith("S-")),
        "alerts_on_fraud": len(alerted & fraud),
        "everything_equal": all(live[table] == control[table] for table in live),
    }


def by_release(conninfo: str) -> list[dict]:
    """How many transactions each release scored and how many alerts it raised, oldest first.

    リリースごとに、採点した取引の数と、出したアラートの数。古い順。
    """
    with psycopg.connect(conninfo) as connection:
        rows = connection.execute(
            "SELECT model_version, rules_version, count(*), count(*) FILTER (WHERE band <> 'none'), "
            "count(*) FILTER (WHERE band = 'high') FROM scores GROUP BY 1, 2 ORDER BY min(scored_at)"
        ).fetchall()
    names = ("model_version", "rules_version", "transactions", "alerts", "high")
    return [dict(zip(names, row, strict=True)) for row in rows]


def cases_of(conninfo: str, rules: str) -> dict:
    """The cases that hold an alert of the release with these rules, and those that hold no other alert.

    このルールのリリースのアラートを持つケースの数と、そのうち、ほかのアラートを持たないケースの数。
    """
    with psycopg.connect(conninfo) as connection:
        touched, only = connection.execute(
            "WITH bad AS ("
            "  SELECT a.case_id FROM alerts a JOIN scores s USING (txn_id) WHERE s.rules_version = %s) "
            "SELECT count(DISTINCT case_id), count(DISTINCT case_id) FILTER (WHERE NOT EXISTS ("
            "  SELECT 1 FROM alerts a JOIN scores s USING (txn_id) "
            "  WHERE a.case_id = bad.case_id AND s.rules_version IS DISTINCT FROM %s)) FROM bad",
            (rules, rules),
        ).fetchone()
    return {"cases_with_an_alert_of_the_bad_release": touched, "of_them_opened_by_it_alone": only}


def drill(settings: Settings, good: str, bad: str, local: bool) -> dict:
    """Run the whole drill and return what happened, with the times.

    訓練の全体を実行し、起きたことを、時刻と一緒に返す。
    """
    with contextlib.ExitStack() as stack:
        work = Path(stack.enter_context(tempfile.TemporaryDirectory()))
        good_commit, bad_commit = code_of(good, work / "good"), code_of(bad, work / "bad")
        good_manifest, good_says = manifest_of(good_commit, work / "good", local)
        bad_manifest, bad_says = manifest_of(bad_commit, work / "bad", local)
        data = work / "data"
        dataset(data)
        live = stack.enter_context(scratch_database(settings))
        control = stack.enter_context(scratch_database(settings))
        ordinary, sale, fraud = traffic(data, live)
        protected_events(data, control)
        topics = {name: f"transactions.drill-{name}-{secrets.token_hex(3)}" for name in ("live", "control")}
        ensure_topics(
            settings.kafka_bootstrap, [*topics.values(), *(f"{t}.dead-letters" for t in topics.values())]
        )
        stack.callback(remove_topics, list(topics.values()))
        total = len(ordinary) + len(sale)
        before_bad, during_bad = sale[:800], sale[800:1500]
        after_bad = sale[1500:]
        result: dict = {
            "good_release": {
                "commit": good_commit,
                "rules": good_says["rules"],
                "gates": good_says.get("gates", {}),
            },
            "bad_release": {
                "commit": bad_commit,
                "rules": bad_says["rules"],
                "gates": bad_says.get("gates", {}),
            },
            "manifests_from": "this machine (trial run)" if local else "the pipeline's release artifacts",
            "traffic": {
                "ordinary_days": len(ordinary),
                "sale_day": len(sale),
                "of_them_sale_purchases_by_good_customers": sum(
                    1 for e in sale if e["txn_id"].startswith("S-")
                ),
                "fraud_in_all": len(fraud),
            },
        }

        # The control: the same traffic, scored by the good release alone.
        # 対照: 同じ取引を、正常なリリースだけで採点する。
        alone = Worker(work / "good", good_manifest, control, topics["control"])
        stack.callback(alone.stop)
        alone.start()
        send(settings, topics["control"], ordinary + sale, 800)
        until_stored(control, total)
        time.sleep(IDLE_SECONDS)
        alone.stop()

        # 1. The good release at work. / 正常なリリースが動いている。
        worker = Worker(work / "good", good_manifest, live, topics["live"])
        stack.callback(lambda: worker.stop())
        worker.start()
        result["good_release"]["said_at_start"] = worker.said()
        send(settings, topics["live"], ordinary + before_bad, 800)
        until_stored(live, len(ordinary) + len(before_bad))
        with psycopg.connect(live["app"]) as connection:
            result["health_before"] = releases.health(connection)

        # The bad code cannot pass as the good release. / 悪いコードは、正常なリリースを名乗れない。
        posing = Worker(work / "bad", good_manifest, live, f"{topics['live']}.unused")
        try:
            posing.start()
            result["bad_code_with_the_good_manifest"] = "started (it must not)"
        except RuntimeError as refusal:
            result["bad_code_with_the_good_manifest"] = f"refused to start: {str(refusal)[:300]}"
        finally:
            posing.stop()

        # 2. The bad release is deployed. / 悪いリリースを配布する。
        worker.stop()
        worker = Worker(work / "bad", bad_manifest, live, topics["live"])
        worker.start()
        deployed = time.monotonic()
        result["bad_release"]["said_at_start"] = worker.said()
        sender = stack.enter_context(
            contextlib.closing(_Background(send, settings, topics["live"], during_bad, 50))
        )

        # 3. Detection. / 検知。
        while True:
            with psycopg.connect(live["app"]) as connection:
                health = releases.health(connection)
            if not health["healthy"]:
                break
            if time.monotonic() - deployed > 120:
                raise RuntimeError("the health check did not notice the bad release within two minutes")
            time.sleep(1)
        detected = time.monotonic()
        result["detection"] = {
            "seconds_after_the_deployment": round(detected - deployed, 1),
            "health": health,
        }

        # 4. Roll back, while the sale's traffic keeps coming. / 戻す。セールの取引は、届き続けている。
        since = datetime.now(UTC)
        worker.stop()
        worker = Worker(work / "good", good_manifest, live, topics["live"])
        result["rollback"] = {"seconds_until_the_good_release_had_started": worker.start()}
        result["rollback"]["said_at_start"] = worker.said()
        until_scored_by(live, good_says["rules"], since)
        rolled_back = time.monotonic()
        result["rollback"]["seconds_until_the_good_release_scored_again"] = round(rolled_back - detected, 1)
        sender.wait()
        send(settings, topics["live"], after_bad, 100)
        until_stored(live, total)
        time.sleep(IDLE_SECONDS)
        traffic_done = time.monotonic()
        worker.stop()

        # 5. Find and repair what the bad release scored. / 悪いリリースが採点したものを探し、直す。
        result["affected"] = {"by_release": by_release(live["app"])} | cases_of(
            live["app"], bad_says["rules"]
        )
        result["before_the_repair"] = compared(state_of(live["app"]), state_of(control["app"]), fraud)
        owner = conninfo_to_dict(live["owner"])
        began = time.monotonic()
        command = [sys.executable, "-m", "riskcopilot.scoring.rescore", "--scored-by"]
        command += [bad_says["fraud_model"]["version"], bad_says["rules"]]
        as_owner = {"POSTGRES_DB": owner["dbname"], "POSTGRES_USER": owner["user"]}
        as_owner["POSTGRES_PASSWORD"] = owner["password"]
        repaired = run(command, cwd=work / "good", text=True, env=environment_of(work / "good", as_owner))
        result["repair"] = json.loads(repaired.stderr.strip().splitlines()[-1])
        result["repair"]["seconds"] = round(time.monotonic() - began, 1)

        # 6. Verify. / 確認。
        began = time.monotonic()
        result["after_the_repair"] = compared(state_of(live["app"]), state_of(control["app"]), fraud)
        with psycopg.connect(live["app"]) as connection:
            result["health_after"] = releases.health(connection)
        verified = time.monotonic()
        result["after_the_repair"]["seconds"] = round(verified - began, 1)
        waited_for_traffic = traffic_done - rolled_back
        result["times"] = {
            "detection_seconds": result["detection"]["seconds_after_the_deployment"],
            "rollback_seconds": round(rolled_back - detected, 1),
            "repair_seconds": result["repair"]["seconds"],
            "verification_seconds": result["after_the_repair"]["seconds"],
            "from_detection_to_verified_seconds": round(verified - detected, 1),
            "of_which_waiting_for_the_rest_of_the_sale_traffic": round(waited_for_traffic, 1),
            "limit_seconds": LIMIT_SECONDS,
            "within_the_limit": verified - detected <= LIMIT_SECONDS,
        }
    return result


class _Background:
    """Runs a function in a thread, so that traffic keeps coming while the health check is asked.

    関数をスレッドで動かす。健康の検査を尋ねているあいだも、取引が届き続けるようにするため。
    """

    def __init__(self, function, *arguments) -> None:
        """Start the function at once. / すぐに関数を始める。"""
        import threading

        self.error: Exception | None = None

        def call() -> None:
            """Run and keep an error for `wait`. / 実行し、エラーは `wait` のために取っておく。"""
            try:
                function(*arguments)
            except Exception as error:  # noqa: BLE001 - handed to the caller in `wait`
                self.error = error

        self.thread = threading.Thread(target=call, daemon=True)
        self.thread.start()

    def wait(self) -> None:
        """Wait for the function; raise what it raised. / 関数を待つ。関数が出した例外は、ここで出す。"""
        self.thread.join(300)
        if self.error:
            raise self.error

    def close(self) -> None:
        """Nothing to release; the thread ends with the function. / 片づけるものはない。"""


def main() -> int:
    """Run the drill and write the evidence file; 0 when everything was repaired within the limit.

    訓練を実行し、証拠ファイルを書く。制限時間のうちにすべて直れば 0。
    """
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--good", required=True, help="the commit of the last good release")
    parser.add_argument("--bad", required=True, help="the commit of the bad release")
    parser.add_argument("--local-manifests", action="store_true", help="trial run: do not ask the pipeline")
    parser.add_argument("--out", type=Path, default=EVIDENCE)
    arguments = parser.parse_args()
    result = {"drilled_at": datetime.now(UTC).isoformat(timespec="seconds")}
    result |= drill(get_settings(), arguments.good, arguments.bad, arguments.local_manifests)
    arguments.out.write_text(json.dumps(result, indent=2, default=str) + "\n")
    print(json.dumps(result["times"], indent=2))
    repaired = result["after_the_repair"]["everything_equal"] and result["times"]["within_the_limit"]
    return 0 if repaired else 1


if __name__ == "__main__":
    sys.exit(main())
