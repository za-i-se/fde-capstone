#!/usr/bin/env python3
"""Create or complete a local .env with freshly generated secrets.

For every secret in .env.example whose value is the placeholder, a random value is generated:
the two database passwords (owner and application role), the key that makes tokens, the key
that encrypts the vault, and the password the demo users log in with.

It never changes a value that .env already holds: a new token key would change every token, and
a new vault key would make every stored value unreadable. If .env exists, only the secrets it
does not have yet are appended. No secret is ever printed.
Usage: python3 scripts/make_env.py   (run by `make setup`)

新しく生成したシークレット入りのローカルの .env を作る。既にあれば、足りないものだけを足す。

.env.example の中で、値が仮の値になっているシークレットごとに、ランダムな値を生成する:
DB のパスワード2つ（持ち主用とアプリ用）、トークンを作る鍵、保管庫を暗号化する鍵、
見本の利用者がログインに使うパスワード。

.env に既にある値は決して変えない。トークンの鍵を替えると全トークンが変わり、保管庫の鍵を替えると
保存した値がすべて読めなくなるため。.env があるときは、まだないシークレットだけを末尾に足す。
シークレットは表示しない。
使い方: python3 scripts/make_env.py（`make setup` が実行する）
"""

import base64
import secrets
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
EXAMPLE = ROOT / ".env.example"
TARGET = ROOT / ".env"
PLACEHOLDER = "generated-by-make-setup"
# How each secret is generated. The vault key is exactly 32 random bytes (AES-256), in base64.
# シークレットごとの作り方。保管庫の鍵は、ちょうど 32 バイトの乱数（AES-256）を base64 にしたもの。
GENERATORS = {
    "POSTGRES_PASSWORD": lambda: secrets.token_urlsafe(24),
    "APP_DB_PASSWORD": lambda: secrets.token_urlsafe(24),
    "TOKEN_HMAC_KEY": lambda: secrets.token_urlsafe(48),
    "VAULT_ENC_KEY": lambda: base64.urlsafe_b64encode(secrets.token_bytes(32)).decode(),
    "DEMO_USER_PASSWORD": lambda: secrets.token_urlsafe(18),
    "METRICS_DB_PASSWORD": lambda: secrets.token_urlsafe(24),
    "GRAFANA_ADMIN_PASSWORD": lambda: secrets.token_urlsafe(18),
    "A2A_TOKEN": lambda: secrets.token_urlsafe(32),
    "A2A_SIGNING_KEY": lambda: base64.urlsafe_b64encode(secrets.token_bytes(32)).decode(),
}
# Values made from another one: the public key that goes with the dispute agent's signing key.
# ほかの値から作る値: dispute のエージェントの署名の鍵と組になる、公開鍵。
DERIVED = {"A2A_CARD_PUBLIC_KEY": ("A2A_SIGNING_KEY", lambda private: public_key_of(private))}


def public_key_of(private: str) -> str:
    """The Ed25519 public key of a private key, both in URL-safe base64.

    秘密鍵（URL-safe base64）から、Ed25519 の公開鍵（URL-safe base64）を作る。
    """
    from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
    from cryptography.hazmat.primitives.serialization import Encoding, PublicFormat

    key = Ed25519PrivateKey.from_private_bytes(base64.urlsafe_b64decode(private))
    return base64.urlsafe_b64encode(key.public_key().public_bytes(Encoding.Raw, PublicFormat.Raw)).decode()


def with_derived(values: dict[str, str], present: dict[str, str]) -> dict[str, str]:
    """The derived values that are missing, made from the generated or present values they come from.

    足りない、ほかの値から作る値。作り元は、生成した値か、すでにある値。
    """
    known = present | values
    return {
        name: make(known[source])
        for name, (source, make) in DERIVED.items()
        if name not in present and source in known
    }


def main() -> int:
    """Write .env, or append the secrets that an existing .env lacks. Returns 0.

    It prints the names of the secrets it generated, never their values.

    .env を書く。既にあれば、足りないシークレットを末尾に足す。0 を返す。

    生成したシークレットの名前は表示するが、値は決して表示しない。
    """
    if TARGET.exists():
        present = dict(
            line.split("=", 1) for line in TARGET.read_text(encoding="utf-8").splitlines() if "=" in line
        )
        made = {name: GENERATORS[name]() for name in GENERATORS if name not in present}
        made |= with_derived(made, present)
        missing = list(made)
        if not missing:
            print(".env already exists and is complete; left unchanged")
            return 0
        # A file whose last line has no line break would get the first new secret glued to that line.
        # 最後の行に改行がないファイルでは、足した最初のシークレットが、その行にくっついてしまう。
        existing = TARGET.read_text(encoding="utf-8")
        with open(TARGET, "a", encoding="utf-8") as f:
            if existing and not existing.endswith("\n"):
                f.write("\n")
            f.writelines(f"{name}={made[name]}\n" for name in missing)
        print(f"Added to .env: {', '.join(missing)} (existing values left unchanged)")
        return 0
    made = {name: make() for name, make in GENERATORS.items()}
    made |= with_derived(made, {})
    lines = []
    for line in EXAMPLE.read_text(encoding="utf-8").splitlines():
        name, _, value = line.partition("=")
        if name in made and value == PLACEHOLDER:
            line = f"{name}={made[name]}"
        lines.append(line)
    TARGET.write_text("\n".join(lines) + "\n", encoding="utf-8")
    TARGET.chmod(0o600)
    print(f"Created .env with generated values for: {', '.join(GENERATORS)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
