"""Runtime configuration.

Every setting comes from an environment variable (or a local, git-ignored .env file),
so the same image runs unchanged on a laptop, in CI and in staging.
Secrets are never given a default value here.
"""

from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    app_env: str = "local"  # local | ci | staging


@lru_cache
def get_settings() -> Settings:
    return Settings()
