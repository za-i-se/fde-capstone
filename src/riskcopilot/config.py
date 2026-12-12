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

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """The settings the application reads from the environment (see the top of this file).

    アプリが環境変数から読む設定（詳しくはこのファイルの先頭の説明）。
    """

    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    app_env: str = "local"  # local | ci | staging


@lru_cache
def get_settings() -> Settings:
    """The settings, read once and then cached. Tests call `get_settings.cache_clear()` to read again.

    設定を返す。読むのは最初の1回だけで、あとはキャッシュを使う。
    テストでは `get_settings.cache_clear()` で読み直させる。
    """
    return Settings()
