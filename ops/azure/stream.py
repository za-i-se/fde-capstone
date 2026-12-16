"""The event stream in staging: Redpanda, the scoring worker, and the intake publishing to it.

    uv run python ops/azure/stream.py <suffix> broker           # once: Redpanda
    uv run python ops/azure/stream.py <suffix> worker <commit>  # once: the worker, on a pushed release
    uv run python ops/azure/stream.py <suffix> intake on        # handed-over transactions go to the stream
    uv run python ops/azure/stream.py <suffix> intake off       # back: the intake scores them itself

Staging scored without a stream (ADR 0036). This adds the stream and the worker (ADR 0043):

- Redpanda, one broker, reachable inside the environment only (`redpanda:9092`; its own numbers on
  9644 for Prometheus). Its disk lives as long as the container: what is lost with it is the events
  nobody had read yet, never a stored transaction.
- The worker, the release's image with the worker's command. It gets the application role's
  password and nothing else: no protection key, no model key. Its numbers are on 9102.
- `intake on` needs a release that knows the setting SOURCE_FILES_TO_STREAM. `intake off` is the
  way back if the stream gives trouble: the intake then scores at once, as before.

From then on the pipeline gives the worker each new release, as it does the API.

staging のイベントストリーム: Redpanda、採点の worker、そこへ出す intake。

staging は、ストリームなしで採点していた（ADR 0036）。これは、ストリームと worker を足す（ADR 0043）:

- Redpanda。ブローカー1台。環境の中からだけ届く（`redpanda:9092`。自身の数字は、Prometheus 向けに 9644）。
  ディスクはコンテナと同じ寿命: 一緒に失うのは、まだ誰も読んでいないイベントだけ。保存済みの取引は失わない。
- worker。リリースのイメージを、worker のコマンドで動かす。渡すのは、アプリ用の役割のパスワードだけ:
  保護の鍵も、モデルの鍵も渡さない。数字は 9102。
- `intake on` には、設定 SOURCE_FILES_TO_STREAM を知っているリリースが要る。`intake off` は、ストリームの
  調子が悪いときの戻し方: intake は、前と同じく、その場で採点する。

これ以降、pipeline は、API と同じく、新しいリリースを worker にも渡す。
"""

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from backup import ENVIRONMENT, GROUP, apply, az  # noqa: E402

REDPANDA = "redpandadata/redpanda:v26.3.2"
BROKER = "redpanda:9092"
# One core, one gigabyte for the broker itself (the container has two): a single small broker.
# ブローカー自身に、コア1つとメモリ 1 GB（コンテナは 2 GB）: 小さなブローカー1台。
REDPANDA_ARGS = [
    "redpanda", "start",
    "--kafka-addr", "internal://0.0.0.0:9092",
    "--advertise-kafka-addr", f"internal://{BROKER}",
    "--rpc-addr", "127.0.0.1:33145",
    "--advertise-rpc-addr", "127.0.0.1:33145",
    "--mode", "dev-container",
    "--smp", "1",
    "--memory", "1G",
    "--default-log-level=warn",
]  # fmt: skip
WORKER_COMMAND = ["python", "-m", "riskcopilot.worker"]
# What the worker is given from the API's settings. Nothing that protects or calls a model.
# API の設定のうち、worker に渡すもの。保護の鍵と、モデルを呼ぶための値は、渡さない。
WORKER_SETTINGS = ("APP_ENV", "APP_NOW", "POSTGRES_HOST", "POSTGRES_DB", "APP_DB_PASSWORD", "HOME")


def show(name: str) -> dict:
    """An app as Azure returns it. / Azure が返すアプリの定義。"""
    return json.loads(az("containerapp", "show", "-g", GROUP, "-n", name, "-o", "json"))


def with_port(
    definition: dict, port: int, args: list[str] | None = None, command: list[str] | None = None
) -> dict:
    """An app's definition with one more port open inside the environment, and its command or arguments.

    In: the app as Azure returns it. Example: Redpanda with 9644, where its own numbers are served.

    環境の中に向けてポートをもう1つ開けた、アプリの定義（と、コマンドや引数）。
    入力: Azure が返すアプリの定義。例: Redpanda の 9644（自身の数字を出すポート）。
    """
    configuration, template = definition["properties"]["configuration"], definition["properties"]["template"]
    kept = [
        m for m in (configuration["ingress"].get("additionalPortMappings") or []) if m["targetPort"] != port
    ]
    configuration["ingress"]["additionalPortMappings"] = [
        *kept,
        {"external": False, "targetPort": port, "exposedPort": port},
    ]
    container = template["containers"][0]
    if args:
        container["args"] = args
    if command:
        container["command"], container["args"] = command, []
    return {"properties": {"configuration": configuration, "template": template}}


def worker_settings(api: dict) -> list[str]:
    """The worker's settings, taken from the API's: values, and references to secrets (never a value of one).

    Example: ["APP_ENV=staging", "APP_DB_PASSWORD=secretref:app-db-password", ...].

    worker の設定。API の設定から取る: 値と、シークレットへの参照（シークレットの値は取らない）。
    """
    env = {item["name"]: item for item in api["properties"]["template"]["containers"][0]["env"]}
    taken = [
        f"{name}=secretref:{env[name]['secretRef']}"
        if "secretRef" in env[name]
        else f"{name}={env[name]['value']}"
        for name in WORKER_SETTINGS
        if name in env
    ]
    return [*taken, f"KAFKA_BOOTSTRAP={BROKER}", "METRICS_PORT=9102", "METRICS_HOST=0.0.0.0"]


def identity_of_the_apps() -> str:
    """Out: the ID of the identity the container apps run as. / 出力: コンテナアプリが使う identity の ID。"""
    return az(
        "identity", "show", "-g", GROUP, "-n", "id-riskcopilot-apps", "--query", "id", "-o", "tsv"
    ).strip()


def broker(suffix: str) -> None:
    """Create Redpanda. It has no address that answers from outside.

    Redpanda を作る。外から届くアドレスはない。
    """
    registry, identity = f"riskcopilot{suffix}", identity_of_the_apps()
    az(
        "acr", "import", "-n", registry, "--source", f"docker.io/{REDPANDA}", "--image", REDPANDA,
        "--force", "-o", "none",
    )  # fmt: skip
    az(
        "containerapp", "create", "-g", GROUP, "-n", "redpanda", "--environment", ENVIRONMENT,
        "--image", f"{registry}.azurecr.io/{REDPANDA}", "--registry-server", f"{registry}.azurecr.io",
        "--registry-identity", identity, "--user-assigned", identity,
        "--ingress", "internal", "--transport", "tcp", "--target-port", "9092", "--exposed-port", "9092",
        "--cpu", "1.0", "--memory", "2.0Gi", "--min-replicas", "1", "--max-replicas", "1", "-o", "none",
    )  # fmt: skip
    apply(("containerapp",), "redpanda", with_port(show("redpanda"), 9644, args=REDPANDA_ARGS))
    print(f"created  redpanda: {BROKER} inside the environment, its numbers on 9644, no outside address")


def worker(suffix: str, commit: str) -> None:
    """Create the worker on the release `commit`. It has no address that answers from outside.

    リリース `commit` で worker を作る。外から届くアドレスはない。
    """
    registry, vault, identity = f"riskcopilot{suffix}", f"kv-riskcopilot-{suffix}", identity_of_the_apps()
    secret = f"app-db-password=keyvaultref:https://{vault}.vault.azure.net/secrets/app-db-password,identityref:{identity}"
    az(
        "containerapp", "create", "-g", GROUP, "-n", "worker", "--environment", ENVIRONMENT,
        "--image", f"{registry}.azurecr.io/riskcopilot:{commit}",
        "--registry-server", f"{registry}.azurecr.io",
        "--registry-identity", identity, "--user-assigned", identity,
        "--ingress", "internal", "--transport", "tcp", "--target-port", "9102", "--exposed-port", "9102",
        "--cpu", "0.5", "--memory", "1.0Gi", "--min-replicas", "1", "--max-replicas", "1",
        "--secrets", secret, "--env-vars", *worker_settings(show("api")), "-o", "none",
    )  # fmt: skip
    definition = show("worker")
    container = definition["properties"]["template"]["containers"][0]
    container["command"], container["args"] = WORKER_COMMAND, []
    apply(
        ("containerapp",),
        "worker",
        {
            "properties": {
                "configuration": definition["properties"]["configuration"],
                "template": definition["properties"]["template"],
            }
        },
    )
    print(f"created  worker: {commit[:7]}, reading {BROKER}, its numbers on 9102, no outside address")


def intake(switch: str) -> None:
    """Turn the intake's publishing to the stream on or off.

    intake がストリームへ出すかどうかを切り替える。
    """
    if switch == "on":
        az(
            "containerapp", "update", "-g", GROUP, "-n", "intake",
            "--set-env-vars", "SOURCE_FILES_TO_STREAM=true", f"KAFKA_BOOTSTRAP={BROKER}", "-o", "none",
        )  # fmt: skip
        print("changed  intake: handed-over transactions go to the event stream; the worker scores them")
    else:
        az(
            "containerapp", "update", "-g", GROUP, "-n", "intake",
            "--set-env-vars", "SOURCE_FILES_TO_STREAM=false", "-o", "none",
        )  # fmt: skip
        print("changed  intake: handed-over transactions are scored by the intake itself")


def main() -> int:
    """Run the command named on the command line. / コマンドラインで指定されたコマンドを実行する。"""
    arguments = sys.argv[1:]
    if len(arguments) == 2 and arguments[1] == "broker":
        broker(arguments[0])
    elif len(arguments) == 3 and arguments[1] == "worker":
        worker(arguments[0], arguments[2])
    elif len(arguments) == 3 and arguments[1] == "intake" and arguments[2] in {"on", "off"}:
        intake(arguments[2])
    else:
        print("\n".join(line.strip() for line in __doc__.split("\n")[2:6]))
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
