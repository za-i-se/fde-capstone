"""The dispute agent in staging: its secrets, its container app, and the API told where it is.

    uv run python ops/azure/agents.py <suffix> setup <commit>   # once: secrets, app, API settings
    uv run python ops/azure/agents.py <suffix> show             # what exists; changes nothing

The dispute agent is a service of its own that the API reaches over A2A (ADR 0039). In staging it
runs beside the API with internal ingress only: nothing outside the environment reaches it. Two new
secrets go to the key vault, made here and never printed: the token the API sends, and the key the
agent signs its card with. The card's public key is not secret and is an ordinary setting of the
API. From then on the pipeline gives the agent each new release, as it does the API.

staging の dispute のエージェント: そのシークレット、container app、API にその場所を教えること。

dispute のエージェントは、API が A2A で話しかける、別のサービス（ADR 0039）。staging では、API の隣で、
内部の ingress だけで動く: 環境の外からは届かない。新しいシークレットを2つ、ここで作って key vault に置く
（表示はしない）: API が送る token と、エージェントがカードに署名する鍵。カードの公開鍵は秘密ではないので、
API の普通の設定にする。これ以降、pipeline は、API と同じく、新しいリリースをエージェントにも渡す。
"""

import base64
import json
import os
import secrets
import sys
import tempfile
from pathlib import Path

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

sys.path.insert(0, str(Path(__file__).resolve().parent))
from backup import ENVIRONMENT, GROUP, apply, az  # noqa: E402

NAME = "dispute-agent"
ADDRESS = f"http://{NAME}"
# The image starts the API; the agent's container is given this command instead (the address is all
# interfaces of the container, which only the environment's internal ingress reaches).
# image は API を起動する。エージェントのコンテナには、代わりにこのコマンドを渡す（住所はコンテナのすべての
# インターフェース。届くのは、環境の内部の ingress だけ）。
COMMAND = ["uvicorn", "riskcopilot.agents.dispute_agent:create_app", "--factory", "--port", "8000"]
COMMAND += ["--host", "0.0.0.0"]  # noqa: S104 - inside the container, behind internal ingress


def public_of(private: str) -> str:
    """The public key of a private Ed25519 key, both in URL-safe base64. / 秘密鍵に対応する公開鍵。"""
    key = Ed25519PrivateKey.from_private_bytes(base64.urlsafe_b64decode(private))
    return base64.urlsafe_b64encode(key.public_key().public_bytes_raw()).decode()


def _secret(vault: str, name: str) -> str | None:
    """A secret's value, or None if it does not exist. Never printed.

    シークレットの値。なければ None。表示しない。
    """
    try:
        return az(
            "keyvault", "secret", "show", "--vault-name", vault, "-n", name, "--query", "value", "-o", "tsv"
        ).strip()
    # `az` stops the script with SystemExit when a command fails; here that means "not there yet".
    # `az` は、コマンドが失敗すると SystemExit でスクリプトを止める。ここでは「まだない」という意味。
    except (Exception, SystemExit):  # noqa: BLE001 - "not found" and "no access" both mean: make it
        return None


def _put_secret(vault: str, name: str, value: str) -> None:
    """Store a secret from a private temporary file, so that the value is never on a command line.

    シークレットを、一時ファイルから置く。値がコマンドラインに出ないようにするため。
    """
    handle, path = tempfile.mkstemp()
    try:
        with os.fdopen(handle, "w") as file:
            file.write(value)
        az(
            "keyvault",
            "secret",
            "set",
            "--vault-name",
            vault,
            "-n",
            name,
            "--file",
            path,
            "--encoding",
            "utf-8",
            "-o",
            "none",
        )
    finally:
        os.remove(path)


def setup(suffix: str, commit: str) -> None:
    """Make the two secrets if missing, create the agent, and give the API its address, token and key.

    The agent gets the API's settings and database secrets (read from the API, never printed), the
    signing key and the token, and its own address for its card.

    足りなければシークレットを2つ作り、エージェントを作り、API にその住所・token・公開鍵を渡す。
    エージェントには、API の設定とデータベースのシークレット（API から読む。表示しない）、署名の鍵と token、
    カードに書く自分の住所を渡す。
    """
    registry, vault = f"riskcopilot{suffix}", f"kv-riskcopilot-{suffix}"
    identity = az(
        "identity", "show", "-g", GROUP, "-n", "id-riskcopilot-apps", "--query", "id", "-o", "tsv"
    ).strip()
    if _secret(vault, "a2a-token") is None:
        _put_secret(vault, "a2a-token", secrets.token_urlsafe(32))
        print("created  secret a2a-token")
    private = _secret(vault, "a2a-signing-key")
    if private is None:
        private = base64.urlsafe_b64encode(Ed25519PrivateKey.generate().private_bytes_raw()).decode()
        _put_secret(vault, "a2a-signing-key", private)
        print("created  secret a2a-signing-key")
    public = public_of(private)

    def ref(name: str) -> str:
        """A key vault reference read with the apps' identity.

        アプリの identity で読む key vault の参照。
        """
        return f"{name}=keyvaultref:https://{vault}.vault.azure.net/secrets/{name},identityref:{identity}"

    api = json.loads(az("containerapp", "show", "-g", GROUP, "-n", "api", "-o", "json"))
    env = api["properties"]["template"]["containers"][0]["env"]
    settings = [
        f"{item['name']}=secretref:{item['secretRef']}"
        if "secretRef" in item
        else f"{item['name']}={item['value']}"
        for item in env
        if not item["name"].startswith(("A2A_", "DISPUTE_AGENT_URL"))
    ]
    az(
        "containerapp", "create", "-g", GROUP, "-n", NAME, "--environment", ENVIRONMENT,
        "--image", f"{registry}.azurecr.io/riskcopilot:{commit}",
        "--registry-server", f"{registry}.azurecr.io",
        "--registry-identity", identity, "--user-assigned", identity,
        "--cpu", "0.5", "--memory", "1.0Gi", "--min-replicas", "1", "--max-replicas", "1",
        "--ingress", "internal", "--target-port", "8000", "--allow-insecure",
        "--secrets", *(ref(name) for name in (
            "app-db-password", "token-hmac-key", "vault-enc-key", "openai-api-key",
            "a2a-token", "a2a-signing-key",
        )),
        "--env-vars", *settings, f"DISPUTE_AGENT_URL={ADDRESS}",
        "A2A_TOKEN=secretref:a2a-token", "A2A_SIGNING_KEY=secretref:a2a-signing-key",
        "-o", "none",
    )  # fmt: skip
    # The command goes in through the definition: az would read "--factory" as one of its own options.
    # コマンドは定義で渡す: az は "--factory" を自分のオプションとして読んでしまうため。
    created = json.loads(az("containerapp", "show", "-g", GROUP, "-n", NAME, "-o", "json"))
    template = created["properties"]["template"]
    template["containers"][0]["command"], template["containers"][0]["args"] = COMMAND, []
    apply(("containerapp",), NAME, {"properties": {"template": template}})
    print(f"created  {NAME}: {commit[:7]}, internal ingress only, {ADDRESS}")
    az("containerapp", "secret", "set", "-g", GROUP, "-n", "api", "--secrets", ref("a2a-token"), "-o", "none")
    az(
        "containerapp", "update", "-g", GROUP, "-n", "api", "--set-env-vars",
        f"DISPUTE_AGENT_URL={ADDRESS}", "A2A_TOKEN=secretref:a2a-token", f"A2A_CARD_PUBLIC_KEY={public}",
        "-o", "none",
    )  # fmt: skip
    print("changed  api: sends to the dispute agent (address, token, card's public key)")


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
        return 0
    for name in ("api", NAME):
        try:
            found = json.loads(az("containerapp", "show", "-g", GROUP, "-n", name, "-o", "json"))
        except (Exception, SystemExit):  # noqa: BLE001 - not created yet
            print(f"{name}: does not exist")
            continue
        names = [item["name"] for item in found["properties"]["template"]["containers"][0]["env"]]
        print(
            f"{name}: {found['properties']['template']['containers'][0]['image'].rsplit(':', 1)[-1][:7]}, "
            f"A2A settings: {sorted(n for n in names if n.startswith(('A2A_', 'DISPUTE_AGENT')))}"
        )
    return 0


if __name__ == "__main__":
    sys.exit(main())
