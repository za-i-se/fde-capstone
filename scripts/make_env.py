#!/usr/bin/env python3
"""Create or complete a local .env with freshly generated secrets.

For every secret in .env.example whose value is the placeholder, a random value is generated:
the two database passwords (owner and application role), the key that makes tokens and the key
that encrypts the vault.

It never changes a value that .env already holds: a new token key would change every token, and
a new vault key would make every stored value unreadable. If .env exists, only the secrets it
does not have yet are appended. No secret is ever printed.
Usage: python3 scripts/make_env.py   (run by `make setup`)

新しく生成したシークレット入りのローカルの .env を作る。既にあれば、足りないものだけを足す。

.env.example の中で、値が仮の値になっているシークレットごとに、ランダムな値を生成する:
DB のパスワード2つ（持ち主用とアプリ用）、トークンを作る鍵、保管庫を暗号化する鍵。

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
}


def main() -> int:
    """Write .env, or append the secrets that an existing .env lacks. Returns 0.

    It prints the names of the secrets it generated, never their values.

    .env を書く。既にあれば、足りないシークレットを末尾に足す。0 を返す。

    生成したシークレットの名前は表示するが、値は決して表示しない。
    """
    if TARGET.exists():
        present = {line.split("=", 1)[0] for line in TARGET.read_text(encoding="utf-8").splitlines()}
        missing = [name for name in GENERATORS if name not in present]
        if not missing:
            print(".env already exists and is complete; left unchanged")
            return 0
        with open(TARGET, "a", encoding="utf-8") as f:
            f.writelines(f"{name}={GENERATORS[name]()}\n" for name in missing)
        print(f"Added to .env: {', '.join(missing)} (existing values left unchanged)")
        return 0
    lines = []
    for line in EXAMPLE.read_text(encoding="utf-8").splitlines():
        name, _, value = line.partition("=")
        if name in GENERATORS and value == PLACEHOLDER:
            line = f"{name}={GENERATORS[name]()}"
        lines.append(line)
    TARGET.write_text("\n".join(lines) + "\n", encoding="utf-8")
    TARGET.chmod(0o600)
    print(f"Created .env with generated values for: {', '.join(GENERATORS)}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
