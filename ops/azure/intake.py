"""The intake in staging: a share for the inbox, the API writing to it, and the intake reading it.

    uv run python ops/azure/intake.py <suffix> setup <commit>   # once: share, API mount, intake app
    uv run python ops/azure/intake.py <suffix> show             # print the API change; changes nothing

A merchant's evidence and an analyst's case file are taken by the API unopened into an inbox and
read by the intake, a process of its own (ADR 0026). In staging the API ran alone, so a file it
took stayed "being read". This puts the inbox on a private file share that both mount, and starts
the intake beside the API with the API's own settings plus the database owner's password (the
intake writes what the API may not). The intake has no ingress: nothing on the network reaches it.

From then on the pipeline gives the intake each new release, as it does the API.

staging の intake: 受け取り箱の共有、そこに書く API、そこを読む intake。

加盟店の証拠と、アナリストのケースのファイルは、API が開かずに受け取り箱へ置き、別のプロセスである intake が
読む（ADR 0026）。staging では API だけが動いていたので、受け取ったファイルは「読み取り中」のままだった。
これは、受け取り箱を、両方がつなぐ非公開のファイル共有に置き、API の隣に intake を起動する。intake の設定は、
API の設定に、データベースの持ち主のパスワードを足したもの（intake は、API が書けないものを書くため）。
intake には ingress がない: ネットワークのどこからも届かない。

これ以降、pipeline は、API と同じく、新しいリリースを intake にも渡す。
"""

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from backup import ENVIRONMENT, GROUP, apply, az  # noqa: E402

SHARE = "inbox"
MOUNT = "/app/data/uploads/inbox"
VOLUME = {"name": SHARE, "storageType": "AzureFile", "storageName": SHARE}
COMMAND = ["python", "-m", "riskcopilot.ingestion.intake", "--watch", "2"]


def with_inbox(definition: dict, command: list[str] | None = None) -> dict:
    """An app's definition with the inbox share mounted where the code looks for it (and a command).

    In: the app as Azure returns it. Volumes it has already are kept.

    受け取り箱の共有を、コードが探す場所につないだ、アプリの定義（と、コマンド）。
    入力: Azure が返すアプリの定義。すでにある volume は残す。
    """
    template = definition["properties"]["template"]
    template["volumes"] = [v for v in (template.get("volumes") or []) if v["name"] != SHARE] + [VOLUME]
    container = template["containers"][0]
    mounts = [m for m in (container.get("volumeMounts") or []) if m["volumeName"] != SHARE]
    container["volumeMounts"] = [*mounts, {"volumeName": SHARE, "mountPath": MOUNT}]
    if command:
        container["command"], container["args"] = command, []
    return {"properties": {"configuration": definition["properties"]["configuration"], "template": template}}


def show(name: str) -> dict:
    """An app as Azure returns it. / Azure が返すアプリの定義。"""
    return json.loads(az("containerapp", "show", "-g", GROUP, "-n", name, "-o", "json"))


def setup(suffix: str, commit: str) -> None:
    """Create the share, mount it in the API, and create the intake beside it.

    The intake gets the API's settings and secrets (read from the API, never printed) and, in
    addition, the database owner's password from the key vault.

    共有を作り、API につなぎ、その隣に intake を作る。
    intake には、API の設定とシークレット（API から読む。表示はしない）に加えて、データベースの持ち主の
    パスワードを、key vault から渡す。
    """
    store, registry, vault = f"striskcopilot{suffix}", f"riskcopilot{suffix}", f"kv-riskcopilot-{suffix}"
    identity = az(
        "identity", "show", "-g", GROUP, "-n", "id-riskcopilot-apps", "--query", "id", "-o", "tsv"
    ).strip()
    key = az(
        "storage", "account", "keys", "list", "-g", GROUP, "-n", store, "--query", "[0].value", "-o", "tsv"
    ).strip()
    az("storage", "share-rm", "create", "-g", GROUP, "--storage-account", store, "-n", SHARE, "--quota", "1")
    az(
        "containerapp", "env", "storage", "set", "-g", GROUP, "-n", ENVIRONMENT, "--storage-name", SHARE,
        "--azure-file-account-name", store, "--azure-file-account-key", key,
        "--azure-file-share-name", SHARE, "--access-mode", "ReadWrite",
    )  # fmt: skip
    api = show("api")
    apply(("containerapp",), "api", with_inbox(api))
    print("changed  api: the inbox is on the share")

    env = api["properties"]["template"]["containers"][0]["env"]
    settings = [
        f"{item['name']}=secretref:{item['secretRef']}"
        if "secretRef" in item
        else f"{item['name']}={item['value']}"
        for item in env
    ]
    secrets = [
        f"{name}=keyvaultref:https://{vault}.vault.azure.net/secrets/{name},identityref:{identity}"
        for name in (
            "app-db-password",
            "token-hmac-key",
            "vault-enc-key",
            "openai-api-key",
            "postgres-password",
        )
    ]
    az(
        "containerapp", "create", "-g", GROUP, "-n", "intake", "--environment", ENVIRONMENT,
        "--image", f"{registry}.azurecr.io/riskcopilot:{commit}",
        "--registry-server", f"{registry}.azurecr.io",
        "--registry-identity", identity, "--user-assigned", identity,
        "--cpu", "0.5", "--memory", "1.0Gi", "--min-replicas", "1", "--max-replicas", "1",
        "--secrets", *secrets, "--env-vars", *settings, "POSTGRES_PASSWORD=secretref:postgres-password",
        "-o", "none",
    )  # fmt: skip
    apply(("containerapp",), "intake", with_inbox(show("intake"), COMMAND))
    print(f"created  intake: {commit[:7]}, reading {MOUNT} every 2 seconds, no ingress")


def main() -> int:
    """Run the command named on the command line. / コマンドラインで指定されたコマンドを実行する。"""
    if (
        len(sys.argv) < 3
        or sys.argv[2] not in {"setup", "show"}
        or (sys.argv[2] == "setup" and len(sys.argv) != 4)
    ):
        print("\n".join(line.strip() for line in __doc__.split("\n")[2:4]))
        return 2
    if sys.argv[2] == "setup":
        setup(sys.argv[1], sys.argv[3])
    else:
        change = with_inbox(show("api"))["properties"]["template"]
        print(
            json.dumps(
                {"volumes": change["volumes"], "mounts": change["containers"][0]["volumeMounts"]}, indent=2
            )
        )
    return 0


if __name__ == "__main__":
    sys.exit(main())
