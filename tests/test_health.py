from fastapi.testclient import TestClient

from riskcopilot import __version__
from riskcopilot.api.main import create_app
from riskcopilot.config import get_settings


def test_health_reports_ok_and_version():
    """/health answers 200 with status "ok" and the package version.

    /health が 200 を返し、status が "ok"、version がパッケージのバージョンと一致する。
    """
    response = TestClient(create_app()).get("/health")

    assert response.status_code == 200
    assert response.json()["status"] == "ok"
    assert response.json()["version"] == __version__


def test_environment_name_comes_from_the_environment(monkeypatch):
    """The `env` field follows the APP_ENV environment variable (the cache is cleared before and after).

    `env` の値は環境変数 APP_ENV に従う（前後でキャッシュを消す）。
    """
    monkeypatch.setenv("APP_ENV", "ci")
    get_settings.cache_clear()
    try:
        assert TestClient(create_app()).get("/health").json()["env"] == "ci"
    finally:
        get_settings.cache_clear()
