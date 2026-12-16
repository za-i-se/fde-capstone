"""The script that creates the local .env with generated secrets.

生成したシークレット入りのローカルの .env を作るスクリプトを確かめる。
"""

import base64
import importlib.util
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parent.parent / "scripts" / "make_env.py"


@pytest.fixture
def make_env(tmp_path, monkeypatch):
    """The script loaded as a module, pointed at a temporary folder instead of the repository.

    スクリプトをモジュールとして読み込み、リポジトリではなく一時フォルダを向かせる。
    """
    spec = importlib.util.spec_from_file_location("make_env", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    example = tmp_path / ".env.example"
    example.write_text(
        "# a comment\nAPP_ENV=local\nPOSTGRES_PASSWORD=generated-by-make-setup\n"
        "APP_DB_PASSWORD=generated-by-make-setup\n"
        "TOKEN_HMAC_KEY=generated-by-make-setup\nVAULT_ENC_KEY=generated-by-make-setup\n"
        "DEMO_USER_PASSWORD=generated-by-make-setup\n"
        "METRICS_DB_PASSWORD=generated-by-make-setup\nGRAFANA_ADMIN_PASSWORD=generated-by-make-setup\n"
        "A2A_TOKEN=generated-by-make-setup\nA2A_SIGNING_KEY=generated-by-make-setup\n"
        "A2A_CARD_PUBLIC_KEY=generated-by-make-setup\n",
        encoding="utf-8",
    )
    monkeypatch.setattr(module, "EXAMPLE", example)
    monkeypatch.setattr(module, "TARGET", tmp_path / ".env")
    return module


def read(path: Path) -> dict[str, str]:
    """The NAME=value lines of an env file as a dict.

    env ファイルの NAME=value の行を辞書にする。
    """
    lines = [line for line in path.read_text(encoding="utf-8").splitlines() if "=" in line]
    return dict(line.split("=", 1) for line in lines)


def test_new_env_file_gets_generated_secrets_and_none_is_printed(make_env, capsys):
    """Every placeholder is replaced by a random value, the vault key is 32 bytes, nothing is shown.

    仮の値はすべてランダムな値に置き換わり、保管庫の鍵は 32 バイトで、値は表示されない。
    """
    assert make_env.main() == 0
    values = read(make_env.TARGET)
    printed = capsys.readouterr().out

    assert values["APP_ENV"] == "local"
    assert all(values[name] != make_env.PLACEHOLDER for name in make_env.GENERATORS)
    assert len(values["TOKEN_HMAC_KEY"].encode()) >= 32
    assert len(base64.urlsafe_b64decode(values["VAULT_ENC_KEY"])) == 32
    assert all(values[name] not in printed for name in make_env.GENERATORS)
    assert values["A2A_CARD_PUBLIC_KEY"] == make_env.public_key_of(values["A2A_SIGNING_KEY"])
    assert make_env.TARGET.stat().st_mode & 0o077 == 0


def test_existing_values_are_kept_and_missing_secrets_are_added(make_env, capsys):
    """An older .env keeps its password; only the secrets it lacks are appended.

    古い .env のパスワードはそのまま残り、足りないシークレットだけが末尾に足される。
    """
    make_env.TARGET.write_text("APP_ENV=local\nPOSTGRES_PASSWORD=keep-me\n", encoding="utf-8")

    assert make_env.main() == 0
    values = read(make_env.TARGET)
    printed = capsys.readouterr().out

    assert values["POSTGRES_PASSWORD"] == "keep-me"  # noqa: S105 - a test value
    assert {"TOKEN_HMAC_KEY", "VAULT_ENC_KEY"} <= set(values)
    assert values["TOKEN_HMAC_KEY"] not in printed

    before = make_env.TARGET.read_text(encoding="utf-8")
    assert make_env.main() == 0
    assert make_env.TARGET.read_text(encoding="utf-8") == before


def test_secret_is_not_glued_to_a_last_line_without_a_line_break(make_env):
    """A .env whose last line does not end in a line break keeps that value whole.

    最後の行が改行で終わっていない .env でも、その値は、そのまま残る。
    """
    make_env.TARGET.write_text("APP_ENV=local\nOTHER_KEY=keep-me-whole", encoding="utf-8")

    assert make_env.main() == 0
    values = read(make_env.TARGET)

    assert values["OTHER_KEY"] == "keep-me-whole"
    assert {"POSTGRES_PASSWORD", "DEMO_USER_PASSWORD"} <= set(values)
