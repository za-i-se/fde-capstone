from fastapi.testclient import TestClient

from riskcopilot import __version__
from riskcopilot.api.main import create_app
from riskcopilot.config import get_settings


def test_health_reports_ok_and_version():
    response = TestClient(create_app()).get("/health")

    assert response.status_code == 200
    assert response.json()["status"] == "ok"
    assert response.json()["version"] == __version__


def test_environment_name_comes_from_the_environment(monkeypatch):
    monkeypatch.setenv("APP_ENV", "ci")
    get_settings.cache_clear()
    try:
        assert TestClient(create_app()).get("/health").json()["env"] == "ci"
    finally:
        get_settings.cache_clear()
