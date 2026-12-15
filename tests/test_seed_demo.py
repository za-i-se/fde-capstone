"""The seed step of a deployment: what it refuses before it touches anything.

配備先の seed の手順: 何かに触る前に断るもの。
"""

import pytest

from riskcopilot.config import Settings
from scripts import seed_demo


def test_seed_names_every_missing_setting_and_none_when_all_are_there():
    """Without passwords and keys it says which are missing; with all five, none.

    パスワードと鍵がなければ、どれが欠けているかを言う。5つそろっていれば、何も言わない。
    """
    # Given outright, so that the machine's own environment (CI sets some of these) does not answer.
    # 明示して渡す。マシンの環境変数（CI はいくつかを設定している）が答えないようにするため。
    empty = Settings(
        _env_file=None,
        postgres_password=None,
        app_db_password=None,
        token_hmac_key=None,
        vault_enc_key=None,
        demo_user_password=None,
    )
    whole = Settings(
        _env_file=None,
        postgres_password="a",
        app_db_password="b",
        token_hmac_key="c",
        vault_enc_key="d",
        demo_user_password="e",
    )

    assert seed_demo.needed(empty) == [
        "POSTGRES_PASSWORD", "APP_DB_PASSWORD", "TOKEN_HMAC_KEY", "VAULT_ENC_KEY", "DEMO_USER_PASSWORD",
    ]  # fmt: skip
    assert seed_demo.needed(whole) == []


def test_dataset_address_must_be_https_and_is_not_repeated_in_the_error(monkeypatch, tmp_path):
    """An address that is not https is refused before anything is fetched, and the error does not quote it.

    https でないアドレスは、何かを取りに行く前に断る。エラーの文に、アドレスは入れない。
    """
    monkeypatch.setenv(seed_demo.DATA_URL, "http://example.test/dataset.tar.gz?sig=not-a-real-signature")

    with pytest.raises(ValueError, match="must be an https address") as refused:
        seed_demo.dataset(tmp_path)

    assert "not-a-real-signature" not in str(refused.value) and list(tmp_path.iterdir()) == []
