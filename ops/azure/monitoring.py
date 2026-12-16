"""The dashboards in staging: Grafana with Prometheus beside it, and the API's numbers for it to collect.

    uv run python ops/azure/monitoring.py <suffix> setup    # once: share, files, the app, the API's port
    uv run python ops/azure/monitoring.py <suffix> files    # after a dashboard changed: upload and restart

Staging had no dashboards (ADR 0036). This adds them (ADR 0043):

- One container app, `grafana`, with two containers. Grafana is the only new thing with an address
  that answers from outside: HTTPS, and nobody gets in without logging in (the administrator's
  password is in the key vault). Prometheus listens on the app's own address only.
- Everything Grafana shows comes from the files of ops/grafana, the same as on a laptop, on a
  read-only file share. One line differs: Prometheus is at `localhost` here. Nothing is clicked together.
- Grafana reads the database as the role that sees the metrics views only (its password is in the
  key vault since the first provisioning).
- The API opens its numbers (port 9101) inside the environment. The worker and Redpanda do so
  already (stream.py).

What Prometheus collected is lost when the app restarts; the Risk dashboard reads the database and
loses nothing.

staging のダッシュボード: Grafana と、その隣の Prometheus。そして、Prometheus が集める API の数字。

staging には、ダッシュボードがなかった（ADR 0036）。これは、それを足す（ADR 0043）:

- コンテナアプリは1つ（`grafana`）、コンテナは2つ。新しく足すもののうち、外から届くアドレスを持つのは
  Grafana だけ: HTTPS で、ログインしないと誰も入れない（管理者のパスワードは key vault にある）。
  Prometheus は、アプリ自身のアドレスでだけ待ち受ける。
- Grafana が見せるものは、すべて ops/grafana のファイルから来る。ノート PC と同じファイルを、読み取り専用の
  ファイル共有に置く。違うのは1行だけ: ここでは、Prometheus は `localhost` にある。画面で手で組み立てない。
- Grafana は、metrics の view だけが見える役割でデータベースを読む（そのパスワードは、最初の構築のときから
  key vault にある）。
- API は、自分の数字（ポート 9101）を、環境の中に向けて開ける。worker と Redpanda は、すでに開けている
  （stream.py）。

Prometheus が集めたものは、アプリの再起動で失う。Risk のダッシュボードはデータベースを読むので、何も失わない。
"""

import shutil
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from backup import ENVIRONMENT, GROUP, apply, az  # noqa: E402

from stream import show, with_port  # noqa: E402

ROOT = Path(__file__).resolve().parents[2]
SHARE = "monitoring"
VOLUME = {"name": SHARE, "storageType": "AzureFile", "storageName": SHARE}
GRAFANA = "grafana/grafana:13.4.0"
PROMETHEUS = "prom/prometheus:v3.17.0"
LOCAL_PROMETHEUS, HERE_PROMETHEUS = "url: http://prometheus:9090", "url: http://localhost:9090"
# The same switches as on a laptop (compose.yaml): nothing is called outside, nobody signs up.
# In addition, cookies travel over HTTPS only.
# ノート PC（compose.yaml）と同じ設定: 外には何も呼ばない。誰も自分では登録できない。
# 加えて、cookie は HTTPS でだけ送る。
GRAFANA_SETTINGS = [
    "GF_SECURITY_ADMIN_USER=admin",
    "GF_SECURITY_ADMIN_PASSWORD=secretref:grafana-admin-password",
    "METRICS_DB_PASSWORD=secretref:metrics-db-password",
    "GF_AUTH_ANONYMOUS_ENABLED=false",
    "GF_USERS_ALLOW_SIGN_UP=false",
    "GF_ANALYTICS_REPORTING_ENABLED=false",
    "GF_ANALYTICS_CHECK_FOR_UPDATES=false",
    "GF_ANALYTICS_CHECK_FOR_PLUGIN_UPDATES=false",
    "GF_ANALYTICS_FEEDBACK_LINKS_ENABLED=false",
    "GF_NEWS_NEWS_FEED_ENABLED=false",
    "GF_SECURITY_DISABLE_GRAVATAR=true",
    "GF_SNAPSHOTS_EXTERNAL_ENABLED=false",
    "GF_PLUGINS_PREINSTALL_DISABLED=true",
    "GF_PLUGINS_PLUGIN_ADMIN_ENABLED=false",
    "GF_PLUGINS_PUBLIC_KEY_RETRIEVAL_DISABLED=true",
    "GF_PUBLIC_DASHBOARDS_ENABLED=false",
    "GF_DASHBOARDS_DEFAULT_HOME_DASHBOARD_PATH=/var/lib/grafana/dashboards/risk.json",
    "GF_SECURITY_COOKIE_SECURE=true",
    "GF_SECURITY_COOKIE_SAMESITE=strict",
    "GF_SECURITY_STRICT_TRANSPORT_SECURITY=true",
]
PROMETHEUS_ARGS = [
    "--config.file=/etc/prometheus-staging/prometheus.yml",
    "--storage.tsdb.path=/prometheus",
    "--storage.tsdb.retention.time=2d",
    "--storage.tsdb.retention.size=256MB",
    "--web.listen-address=127.0.0.1:9090",
]


def staging_datasources(text: str) -> str:
    """The datasources file for staging: the laptop's, with Prometheus at this app's own address.

    Stops when the line is not there exactly once, so a changed file cannot go up half right.

    staging 用の datasources のファイル: ノート PC のものを、Prometheus のアドレスだけ、
    このアプリ自身に変える。
    その行がちょうど1つでなければ止まる。変わったファイルが、半分だけ正しいまま上がることはない。
    """
    if text.count(LOCAL_PROMETHEUS) != 1:
        raise SystemExit(
            "ops/grafana/provisioning/datasources/datasources.yml: the Prometheus address is not there once"
        )
    return text.replace(LOCAL_PROMETHEUS, HERE_PROMETHEUS)


def with_prometheus(definition: dict, registry: str, address: str) -> dict:
    """Grafana's definition with its files mounted, its public address, and Prometheus beside it.

    In: the app as Azure returns it (one container, Grafana). Out: the part to send back.

    Grafana の定義に、ファイルの mount、公開のアドレス、隣の Prometheus を足したもの。
    入力: Azure が返すアプリの定義（コンテナは Grafana の1つ）。出力: 送り返す部分。
    """
    template = definition["properties"]["template"]
    grafana = next(c for c in template["containers"] if c["name"] != "prometheus")
    grafana["env"] = [e for e in grafana["env"] if e["name"] != "GF_SERVER_ROOT_URL"] + [
        {"name": "GF_SERVER_ROOT_URL", "value": f"https://{address}/"}
    ]
    grafana["volumeMounts"] = [
        {"volumeName": SHARE, "mountPath": "/etc/grafana/provisioning", "subPath": "provisioning"},
        {"volumeName": SHARE, "mountPath": "/var/lib/grafana/dashboards", "subPath": "dashboards"},
    ]
    prometheus = {
        "name": "prometheus",
        "image": f"{registry}.azurecr.io/{PROMETHEUS}",
        "args": PROMETHEUS_ARGS,
        "resources": {"cpu": 0.25, "memory": "0.5Gi"},
        "volumeMounts": [
            {"volumeName": SHARE, "mountPath": "/etc/prometheus-staging", "subPath": "prometheus"}
        ],
    }
    template["containers"] = [grafana, prometheus]
    template["volumes"] = [VOLUME]
    return {"properties": {"configuration": definition["properties"]["configuration"], "template": template}}


def with_numbers(api: dict) -> dict:
    """The API's definition serving its numbers on 9101 inside the environment.

    In: the API as Azure returns it.

    自分の数字を、環境の中に向けて 9101 から出す、API の定義。入力: Azure が返す API の定義。
    """
    change = with_port(api, 9101)
    container = change["properties"]["template"]["containers"][0]
    kept = [e for e in container["env"] if e["name"] not in {"METRICS_PORT", "METRICS_HOST"}]
    container["env"] = [
        *kept,
        {"name": "METRICS_PORT", "value": "9101"},
        # Inside the environment only: the port is not part of the public ingress.
        # 環境の中だけ: このポートは、公開の ingress には含まれない。
        {"name": "METRICS_HOST", "value": "0.0.0.0"},  # noqa: S104
    ]
    return change


def upload(store: str, key: str) -> None:
    """Put the files of ops/grafana and the Prometheus configuration on the share.

    ops/grafana のファイルと、Prometheus の設定を、共有に置く。
    """
    with tempfile.TemporaryDirectory() as folder:
        staged = Path(folder)
        shutil.copytree(ROOT / "ops" / "grafana" / "provisioning", staged / "provisioning")
        shutil.copytree(ROOT / "ops" / "grafana" / "dashboards", staged / "dashboards")
        (staged / "prometheus").mkdir()
        shutil.copy(
            ROOT / "ops" / "prometheus" / "prometheus.staging.yml", staged / "prometheus" / "prometheus.yml"
        )
        datasources = staged / "provisioning" / "datasources" / "datasources.yml"
        datasources.write_text(staging_datasources(datasources.read_text(encoding="utf-8")), encoding="utf-8")
        az(
            "storage", "file", "upload-batch", "--account-name", store, "--account-key", key,
            "--destination", SHARE, "--source", str(staged), "-o", "none",
        )  # fmt: skip
    print(f"uploaded the dashboards, their provisioning and the Prometheus configuration to {SHARE}")


def names(suffix: str) -> tuple[str, str, str, str]:
    """Out: the storage account, the registry, the vault, and the storage account's key (never printed).

    出力: ストレージアカウント、レジストリ、vault、ストレージアカウントの鍵（表示しない）。
    """
    store = f"striskcopilot{suffix}"
    key = az(
        "storage", "account", "keys", "list", "-g", GROUP, "-n", store, "--query", "[0].value", "-o", "tsv"
    )
    return store, f"riskcopilot{suffix}", f"kv-riskcopilot-{suffix}", key.strip()


def setup(suffix: str) -> None:
    """Create the share with its files, Grafana with Prometheus beside it, and open the API's numbers.

    ファイルを置いた共有と、隣に Prometheus を置いた Grafana を作り、API の数字を開ける。
    """
    store, registry, vault, key = names(suffix)
    identity = az(
        "identity", "show", "-g", GROUP, "-n", "id-riskcopilot-apps", "--query", "id", "-o", "tsv"
    ).strip()
    az("storage", "share-rm", "create", "-g", GROUP, "--storage-account", store, "-n", SHARE, "--quota", "1")
    az(
        "containerapp", "env", "storage", "set", "-g", GROUP, "-n", ENVIRONMENT, "--storage-name", SHARE,
        "--azure-file-account-name", store, "--azure-file-account-key", key,
        "--azure-file-share-name", SHARE, "--access-mode", "ReadOnly",
    )  # fmt: skip
    upload(store, key)
    for image in (GRAFANA, PROMETHEUS):
        az(
            "acr",
            "import",
            "-n",
            registry,
            "--source",
            f"docker.io/{image}",
            "--image",
            image,
            "--force",
            "-o",
            "none",
        )
    secrets = [
        f"{name}=keyvaultref:https://{vault}.vault.azure.net/secrets/{name},identityref:{identity}"
        for name in ("grafana-admin-password", "metrics-db-password")
    ]
    az(
        "containerapp", "create", "-g", GROUP, "-n", "grafana", "--environment", ENVIRONMENT,
        "--image", f"{registry}.azurecr.io/{GRAFANA}", "--registry-server", f"{registry}.azurecr.io",
        "--registry-identity", identity, "--user-assigned", identity,
        "--ingress", "external", "--target-port", "3000",
        "--cpu", "0.5", "--memory", "1.0Gi", "--min-replicas", "1", "--max-replicas", "1",
        "--secrets", *secrets, "--env-vars", *GRAFANA_SETTINGS, "-o", "none",
    )  # fmt: skip
    created = show("grafana")
    address = created["properties"]["configuration"]["ingress"]["fqdn"]
    apply(("containerapp",), "grafana", with_prometheus(created, registry, address))
    print("created  grafana: Grafana over HTTPS with a login, Prometheus beside it on the app's own address")
    apply(("containerapp",), "api", with_numbers(show("api")))
    print("changed  api: its numbers are on 9101 inside the environment")
    print(f"https://{address}/")


def files(suffix: str) -> None:
    """Upload the files again and restart Grafana on them.

    ファイルを上げ直し、Grafana を再起動して読ませる。
    """
    store, _, _, key = names(suffix)
    upload(store, key)
    revision = show("grafana")["properties"]["latestRevisionName"]
    az(
        "containerapp",
        "revision",
        "restart",
        "-g",
        GROUP,
        "-n",
        "grafana",
        "--revision",
        revision,
        "-o",
        "none",
    )
    print("restarted grafana")


def main() -> int:
    """Run the command named on the command line. / コマンドラインで指定されたコマンドを実行する。"""
    arguments = sys.argv[1:]
    if len(arguments) != 2 or arguments[1] not in {"setup", "files"}:
        print("\n".join(line.strip() for line in __doc__.split("\n")[2:4]))
        return 2
    (setup if arguments[1] == "setup" else files)(arguments[0])
    return 0


if __name__ == "__main__":
    sys.exit(main())
