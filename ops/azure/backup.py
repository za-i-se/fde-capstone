"""Backups of the staging stores, and a restore that needs nobody.

    uv run python ops/azure/backup.py <suffix> setup    # once: share, mounts, the backup job
    uv run python ops/azure/backup.py <suffix> run      # take a backup now
    uv run python ops/azure/backup.py <suffix> show     # print what `setup` would apply; changes nothing

The stores of staging (PostgreSQL and Qdrant) run as containers, and a container's disk is empty
after every restart (ADR 0036). So that a restart does not cost an hour of seeding:

- a backup job writes a dump of the whole database (with its roles and their password hashes) and
  a snapshot of the vector index to a private file share;
- PostgreSQL, started with an empty disk, loads the dump before it accepts a connection
  (`restore.sh`, run by the image as an init script);
- Qdrant, started without its collection, recovers it from the newest snapshot.

The data itself stays on the container's own disk. A database's files do not belong on a network
share (file locks and permissions are not what PostgreSQL expects); a dump does.

staging のストアのバックアップと、人手の要らない復元。

staging のストア（PostgreSQL と Qdrant）はコンテナで動き、コンテナのディスクは、再起動のたびに空になる
（ADR 0036）。再起動のたびに seed に 1 時間かけずに済むように:

- backup のジョブが、データベース全体の dump（role と、そのパスワードのハッシュを含む）と、
  ベクトル索引の snapshot を、非公開のファイル共有に書く。
- PostgreSQL は、空のディスクで起動したとき、接続を受け付ける前に dump を読み込む
  （`restore.sh`。image が初期化スクリプトとして実行する）。
- Qdrant は、collection なしで起動したとき、いちばん新しい snapshot から復元する。

データそのものは、コンテナ自身のディスクに置いたまま。データベースのファイルは、ネットワーク共有に置く
ものではない（ファイルのロックや権限が、PostgreSQL の前提と合わない）。dump なら置ける。
"""

import json
import subprocess
import sys
import tempfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
GROUP = "rg-riskcopilot-staging"
ENVIRONMENT = "cae-riskcopilot"
SHARE = "backup"
COLLECTION = "chunks"
VOLUME = {"name": SHARE, "storageType": "AzureFile", "storageName": SHARE}

# What the backup job runs. The dump is written beside the old one and takes its place only when
# it is whole; the snapshot is written by Qdrant itself, straight to the share.
# backup のジョブが実行する内容。dump は古いものの隣に書き、全部そろってから入れ替える。
# snapshot は Qdrant 自身が、共有に直接書く。
BACKUP = rf"""set -e
pg_dumpall -h postgres -U riskcopilot -f /tmp/all.sql
gzip -c /tmp/all.sql > /backup/postgres/all.sql.gz.new
mv /backup/postgres/all.sql.gz.new /backup/postgres/all.sql.gz
MADE=$(wget -qO- --post-data='' http://qdrant/collections/{COLLECTION}/snapshots)
NAME=$(echo "$MADE" | sed -n 's/.*"name":"\([^"]*\)".*/\1/p')
test -s "/backup/qdrant/{COLLECTION}/$NAME"
for old in $(ls -t /backup/qdrant/{COLLECTION}/*.snapshot | tail -n +2); do rm -f "$old" "$old.checksum"; done
ls -l /backup/postgres /backup/qdrant/{COLLECTION}
echo "backup: done"
"""

# How Qdrant starts: with the newest snapshot when it has no collection, as usual otherwise. (Given
# a snapshot while the collection exists, Qdrant refuses to start.)
# Qdrant の起動のしかた: collection がなければ、いちばん新しい snapshot から。あれば、ふつうに。
# （collection があるのに snapshot を渡すと、Qdrant は起動を断る。）
RECOVER = (
    f"S=$(ls -t /qdrant/snapshots/{COLLECTION}/*.snapshot 2>/dev/null | head -1); "
    f'if [ -n "$S" ] && [ ! -d /qdrant/storage/collections/{COLLECTION} ]; then echo "restore: from $S"; '
    f'exec ./entrypoint.sh --snapshot "$S:{COLLECTION}"; fi; '
    'echo "restore: nothing to restore"; exec ./entrypoint.sh'
)


def az(*arguments: str) -> str:
    """Run one `az` command; out: what it printed. Stops the script when the command fails.

    `az` のコマンドを1つ実行する。出力: 表示された内容。コマンドが失敗したら、スクリプトを止める。
    """
    done = subprocess.run(  # noqa: S603
        ["az", *arguments, "--only-show-errors"],  # noqa: S607
        capture_output=True,
        text=True,
        check=False,
    )
    if done.returncode != 0:
        raise SystemExit(f"az {' '.join(arguments[:3])} failed: {done.stderr.strip()[:300]}")
    return done.stdout


def waiting(port: int) -> list[dict]:
    """A start-up probe that gives a store ten minutes to restore before anyone calls it failed.

    While PostgreSQL loads the dump it does not listen on the network yet.

    起動の確認（probe）。ストアが復元を終えるまで、10 分は「失敗」と見なさない。
    PostgreSQL は、dump を読み込んでいるあいだ、まだネットワークで待ち受けていない。
    """
    return [
        {
            "type": "Startup",
            "tcpSocket": {"port": port},
            "periodSeconds": 10,
            "failureThreshold": 60,
            "timeoutSeconds": 3,
        }
    ]


def store_with_restore(name: str, definition: dict) -> dict:
    """The change to one store's definition that makes it restore itself.

    In: the definition as Azure returns it.

    Out: the part to send back (configuration and template). PostgreSQL gets the share at /backup
    and its `initdb` folder as the image's init scripts; Qdrant gets its `qdrant` folder as the
    place for snapshots and the start command that recovers from the newest one.

    ストア1つの定義を、自分で復元するように変える。入力: Azure が返す定義。
    出力: 送り返す部分（configuration と template）。PostgreSQL には、共有を /backup に、その `initdb`
    フォルダーを image の初期化スクリプトの場所につなぐ。Qdrant には、`qdrant` フォルダーを snapshot の
    置き場所としてつなぎ、いちばん新しい snapshot から復元する起動コマンドを与える。
    """
    template = definition["properties"]["template"]
    template.pop("revisionSuffix", None)
    template["volumes"] = [VOLUME]
    container = template["containers"][0]
    if name == "postgres":
        container["volumeMounts"] = [
            {"volumeName": SHARE, "mountPath": "/backup"},
            {"volumeName": SHARE, "mountPath": "/docker-entrypoint-initdb.d", "subPath": "initdb"},
        ]
        container["probes"] = waiting(5432)
    else:
        container["volumeMounts"] = [
            {"volumeName": SHARE, "mountPath": "/qdrant/snapshots", "subPath": "qdrant"}
        ]
        container["command"], container["args"] = ["sh", "-c"], [RECOVER]
        container["probes"] = waiting(6333)
    return {"properties": {"configuration": definition["properties"]["configuration"], "template": template}}


def job_with_backup(definition: dict) -> dict:
    """The change that gives the backup job its script and the share. In: the job as Azure returns it.

    backup のジョブに、スクリプトと共有を与える変更。入力: Azure が返すジョブの定義。
    """
    template = definition["properties"]["template"]
    template["volumes"] = [VOLUME]
    container = template["containers"][0]
    container["name"] = "backup"
    container["command"], container["args"] = ["sh", "-c"], [BACKUP]
    container["volumeMounts"] = [{"volumeName": SHARE, "mountPath": "/backup"}]
    template["containers"] = [container]
    return {"properties": {"configuration": definition["properties"]["configuration"], "template": template}}


def apply(kind: tuple[str, ...], name: str, change: dict) -> None:
    """Send one changed definition to Azure, through a file that is deleted afterwards.

    変えた定義を1つ、Azure に送る。ファイルを通して渡し、あとで消す。
    """
    with tempfile.NamedTemporaryFile("w", suffix=".json", delete=False) as handle:
        json.dump(change, handle)
    try:
        az(*kind, "update", "-g", GROUP, "-n", name, "--yaml", handle.name, "-o", "none")
    finally:
        Path(handle.name).unlink()


def changes() -> dict[str, dict]:
    """Read the two stores and the job from Azure and work out the three changes. Changes nothing.

    2つのストアとジョブを Azure から読み、3つの変更を求める。何も変えない。
    """
    stores = {
        name: store_with_restore(
            name, json.loads(az("containerapp", "show", "-g", GROUP, "-n", name, "-o", "json"))
        )
        for name in ("postgres", "qdrant")
    }
    job = json.loads(az("containerapp", "job", "show", "-g", GROUP, "-n", "backup", "-o", "json"))
    return {**stores, "backup": job_with_backup(job)}


def setup(suffix: str) -> None:
    """Create the share, link it, upload the restore script, create the job, change the stores.

    Changing a store starts it again, with an empty disk: take a backup first (`run`) when there is
    data worth keeping, and expect the stores to come back from that backup.

    共有を作り、環境につなぎ、復元のスクリプトを上げ、ジョブを作り、ストアを変える。
    ストアを変えると、空のディスクで起動し直す。残したいデータがあるなら、先にバックアップを取る（`run`）。
    ストアは、そのバックアップから戻る。
    """
    store, registry, vault = f"striskcopilot{suffix}", f"riskcopilot{suffix}", f"kv-riskcopilot-{suffix}"
    identity = az(
        "identity", "show", "-g", GROUP, "-n", "id-riskcopilot-apps", "--query", "id", "-o", "tsv"
    ).strip()
    key = az(
        "storage", "account", "keys", "list", "-g", GROUP, "-n", store, "--query", "[0].value", "-o", "tsv"
    )
    key = key.strip()
    az("storage", "share-rm", "create", "-g", GROUP, "--storage-account", store, "-n", SHARE, "--quota", "5")
    az(
        "containerapp", "env", "storage", "set", "-g", GROUP, "-n", ENVIRONMENT, "--storage-name", SHARE,
        "--azure-file-account-name", store, "--azure-file-account-key", key,
        "--azure-file-share-name", SHARE, "--access-mode", "ReadWrite",
    )  # fmt: skip
    for folder in ("initdb", "postgres", "qdrant"):
        az(
            "storage",
            "directory",
            "create",
            "--account-name",
            store,
            "--account-key",
            key,
            "-s",
            SHARE,
            "-n",
            folder,
        )
    az(
        "storage", "file", "upload", "--account-name", store, "--account-key", key, "-s", SHARE,
        "--source", str(HERE / "restore.sh"), "-p", "initdb/restore.sh",
    )  # fmt: skip
    az(
        "containerapp", "job", "create", "-g", GROUP, "-n", "backup", "--environment", ENVIRONMENT,
        "--trigger-type", "Manual", "--replica-timeout", "1800", "--replica-retry-limit", "0",
        "--image", f"{registry}.azurecr.io/postgres:17-alpine", "--registry-server", f"{registry}.azurecr.io",
        "--registry-identity", identity, "--user-assigned", identity, "--cpu", "0.5", "--memory", "1.0Gi",
        "--secrets",
        f"postgres-password=keyvaultref:https://{vault}.vault.azure.net/secrets/postgres-password,identityref:{identity}",
        "--env-vars", "PGPASSWORD=secretref:postgres-password",
    )  # fmt: skip
    found = changes()
    apply(("containerapp", "job"), "backup", found["backup"])
    for name in ("postgres", "qdrant"):
        apply(("containerapp",), name, found[name])
        print(f"changed  {name}: it restores itself from the share when it starts empty")


def main() -> int:
    """Run the command named on the command line. / コマンドラインで指定されたコマンドを実行する。"""
    if len(sys.argv) != 3 or sys.argv[2] not in {"setup", "run", "show"}:
        print("\n".join(line.strip() for line in __doc__.split("\n")[2:5]))
        return 2
    suffix, command = sys.argv[1:]
    if command == "setup":
        setup(suffix)
    elif command == "run":
        started = az(
            "containerapp", "job", "start", "-g", GROUP, "-n", "backup", "--query", "name", "-o", "tsv"
        )
        print(
            f"started  {started.strip()}; follow it with: "
            f"az containerapp job execution list -g {GROUP} -n backup -o table"
        )
    else:
        print(json.dumps(changes(), indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main())
