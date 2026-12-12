#!/usr/bin/env python3
"""Create a local .env from .env.example with a freshly generated database password.

It never overwrites an existing .env and never prints the password.
Usage: python3 scripts/make_env.py   (run by `make setup`)

.env.example から、新しく生成した DB パスワード入りのローカルの .env を作る。

既にある .env は上書きせず、パスワードは表示しない。
使い方: python3 scripts/make_env.py（`make setup` が実行する）
"""

import secrets
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
EXAMPLE = ROOT / ".env.example"
TARGET = ROOT / ".env"


def main() -> int:
    """Create .env from .env.example, replacing the placeholder password with a random one.

    Returns 0 (also when .env already exists; that file is left untouched).

    .env.example から .env を作り、仮のパスワードをランダムなものに置き換える。

    0 を返す（.env が既にある場合も 0 で、そのファイルには触れない）。
    """
    if TARGET.exists():
        print(".env already exists; left unchanged")
        return 0
    lines = []
    for line in EXAMPLE.read_text(encoding="utf-8").splitlines():
        if line.startswith("POSTGRES_PASSWORD="):
            line = f"POSTGRES_PASSWORD={secrets.token_urlsafe(24)}"
        lines.append(line)
    TARGET.write_text("\n".join(lines) + "\n", encoding="utf-8")
    TARGET.chmod(0o600)
    print("Created .env with a generated POSTGRES_PASSWORD")
    return 0


if __name__ == "__main__":
    sys.exit(main())
