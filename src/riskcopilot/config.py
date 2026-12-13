"""Runtime configuration.

Every setting comes from an environment variable (or a local, git-ignored .env file),
so the same image runs unchanged on a laptop, in CI and in staging.
Secrets are never given a default value here.

実行時の設定。

設定はすべて環境変数（または git 対象外のローカルの .env）から読む。
そのため同じイメージが、手元でも CI でもステージングでも、変更なしで動く。
シークレットには、ここで既定値を与えない。
"""

from functools import lru_cache

from pydantic import SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """The settings the application reads from the environment (see the top of this file).

    アプリが環境変数から読む設定（詳しくはこのファイルの先頭の説明）。
    """

    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    app_env: str = "local"  # local | ci | staging

    # Keys of the protection layer. `SecretStr` keeps them out of logs and error messages.
    # They are optional here so that parts which do not protect data (the health check) start
    # without them; `build_protector` refuses to work when they are missing.
    # 保護の層の鍵。`SecretStr` にしておくと、ログやエラーメッセージに出ない。
    # ここでは省略できるようにしてある。データを保護しない部分（ヘルスチェック）が、鍵なしで
    # 起動できるようにするため。鍵がなければ `build_protector` が動作を拒否する。
    token_hmac_key: SecretStr | None = None
    vault_enc_key: SecretStr | None = None


@lru_cache
def get_settings() -> Settings:
    """The settings, read once and then cached. Tests call `get_settings.cache_clear()` to read again.

    設定を返す。読むのは最初の1回だけで、あとはキャッシュを使う。
    テストでは `get_settings.cache_clear()` で読み直させる。
    """
    return Settings()
