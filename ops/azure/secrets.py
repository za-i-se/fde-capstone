"""Create the staging environment's secrets in its key vault. No value is printed or kept on disk.

    uv run python ops/azure/secrets.py kv-riskcopilot-<suffix>

Staging gets secrets of its own: database passwords, the token key, the vault key, the demo
password and the Grafana password are generated here, new, and never reuse a local one. The one
value that is copied is the model provider's key, from the local .env, because it is issued
elsewhere. A secret that already exists in the vault is left as it is, so a second run changes nothing.

A value goes to `az` through a file that only this user can read and that is deleted at once; it
is not put on a command line, where other processes could see it.

staging 環境のシークレットを、その Key Vault の中に作る。値は、表示しないし、ディスクにも残さない。

staging には、専用のシークレットを用意する: データベースのパスワード、トークンの鍵、保管庫の鍵、デモ用の
パスワード、Grafana のパスワードは、ここで新しく作る。手元のものは使い回さない。写すのは、モデルの
プロバイダーの鍵だけ（手元の .env から）。よそで発行されたものだから。Key Vault にすでにあるシークレットは、
そのままにする。だから、もう一度動かしても、何も変わらない。

値は、このユーザーだけが読めるファイルを通して `az` に渡し、すぐに消す。コマンドラインには載せない
（ほかのプロセスから見えるため）。
"""

import base64
import os
import secrets
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def local_setting(name: str) -> str:
    """The value of one setting in the local .env, or "" when it is not there.

    手元の .env にある設定の値。なければ ""。
    """
    for line in (ROOT / ".env").read_text(encoding="utf-8").splitlines():
        key, found, value = line.partition("=")
        if found and key == name:
            return value
    return ""


def wanted() -> dict[str, str]:
    """The secrets of a staging environment and a value for each.

    staging のシークレットと、それぞれの値。
    """
    return {
        "postgres-password": secrets.token_urlsafe(24),
        "app-db-password": secrets.token_urlsafe(24),
        "metrics-db-password": secrets.token_urlsafe(24),
        "token-hmac-key": secrets.token_urlsafe(48),
        "vault-enc-key": base64.urlsafe_b64encode(secrets.token_bytes(32)).decode(),
        "demo-user-password": secrets.token_urlsafe(12),
        "grafana-admin-password": secrets.token_urlsafe(18),
        "openai-api-key": local_setting("OPENAI_API_KEY"),
    }


def az(*arguments: str) -> subprocess.CompletedProcess:
    """Run one `az` command and return what it printed. / `az` のコマンドを1つ実行し、出力を返す。"""
    return subprocess.run(["az", *arguments], capture_output=True, text=True, check=False)  # noqa: S603, S607


def main() -> int:
    """Create what is missing in the vault named on the command line; print names only.

    コマンドラインで指定した Key Vault に、足りないものを作る。表示するのは名前だけ。
    """
    if len(sys.argv) != 2:
        print(__doc__.split("\n")[2].strip())
        return 2
    vault = sys.argv[1]
    there = az(
        "keyvault", "secret", "list", "--vault-name", vault, "--query", "[].name", "-o", "tsv"
    ).stdout.split()
    failed = False
    for name, value in wanted().items():
        if name in there:
            print(f"kept     {name}")
            continue
        if not value:
            print(f"missing  {name}: no value to copy from .env")
            continue
        with tempfile.NamedTemporaryFile("w", delete=False) as handle:
            os.chmod(handle.name, 0o600)
            handle.write(value)
        try:
            done = az(
                "keyvault", "secret", "set", "--vault-name", vault, "--name", name,
                "--file", handle.name, "--encoding", "utf-8", "--only-show-errors", "-o", "none",
            )  # fmt: skip
        finally:
            os.unlink(handle.name)
        failed = failed or done.returncode != 0
        print(f"created  {name}" if done.returncode == 0 else f"FAILED   {name}: {done.stderr.strip()[:160]}")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
