"""What the staging scripts for the stream and the dashboards send to Azure, without calling Azure.

staging のストリームとダッシュボードのスクリプト（ops/azure）が Azure に送る内容。Azure は呼ばない。
"""

import sys
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "ops" / "azure"))

import monitoring  # noqa: E402
import stream  # noqa: E402


def app(env: list[dict], ingress: dict) -> dict:
    """A container app as Azure returns it, with one container. / Azure が返す、コンテナ1つのアプリ。"""
    return {
        "properties": {
            "configuration": {"ingress": ingress},
            "template": {"containers": [{"name": "main", "image": "x", "env": env}]},
        }
    }


def test_the_worker_gets_the_application_password_and_no_key_that_protects_or_calls_a_model():
    """From the API's settings the worker takes the database ones only; secrets stay references.

    API の設定から worker が取るのは、データベースのものだけ。シークレットは、参照のまま。
    """
    api = app(
        [
            {"name": "APP_ENV", "value": "staging"},
            {"name": "APP_DB_PASSWORD", "secretRef": "app-db-password"},
            {"name": "TOKEN_HMAC_KEY", "secretRef": "token-hmac-key"},
            {"name": "VAULT_ENC_KEY", "secretRef": "vault-enc-key"},
            {"name": "OPENAI_API_KEY", "secretRef": "openai-api-key"},
        ],
        {},
    )

    settings = stream.worker_settings(api)

    assert "APP_ENV=staging" in settings and "APP_DB_PASSWORD=secretref:app-db-password" in settings
    assert "KAFKA_BOOTSTRAP=redpanda:9092" in settings and "METRICS_PORT=9102" in settings
    assert not [s for s in settings if s.startswith(("TOKEN_HMAC_KEY", "VAULT_ENC_KEY", "OPENAI_API_KEY"))]


def test_a_port_for_the_numbers_is_opened_inside_the_environment_only_and_only_once():
    """The extra port is never external, and applying the change twice leaves one mapping.

    足すポートは、外には開けない。同じ変更を2回当てても、対応は1つのまま。
    """
    once = stream.with_port(app([], {"external": True, "targetPort": 8000}), 9101)
    twice = stream.with_port(
        {"properties": once["properties"]},
        9101,
    )

    mappings = twice["properties"]["configuration"]["ingress"]["additionalPortMappings"]

    assert mappings == [{"external": False, "targetPort": 9101, "exposedPort": 9101}]
    assert twice["properties"]["configuration"]["ingress"]["targetPort"] == 8000


def test_the_api_serves_its_numbers_on_the_port_prometheus_is_told_to_read():
    """The API's metrics port, the opened port and the staging scrape target are the same number.

    API の metrics のポート、開けるポート、staging の収集先は、同じ番号。
    """
    change = monitoring.with_numbers(app([{"name": "APP_ENV", "value": "staging"}], {"targetPort": 8000}))
    env = {e["name"]: e["value"] for e in change["properties"]["template"]["containers"][0]["env"]}
    scraped = yaml.safe_load(
        (ROOT / "ops" / "prometheus" / "prometheus.staging.yml").read_text(encoding="utf-8")
    )
    targets = {job["job_name"]: job["static_configs"][0]["targets"][0] for job in scraped["scrape_configs"]}
    local = yaml.safe_load((ROOT / "ops" / "prometheus" / "prometheus.yml").read_text(encoding="utf-8"))

    assert env["METRICS_PORT"] == "9101" and env["APP_ENV"] == "staging"
    assert targets == {"api": "api:9101", "worker": "worker:9102", "redpanda": "redpanda:9644"}
    assert [job["job_name"] for job in local["scrape_configs"]] == list(targets)


def test_grafana_in_staging_reads_the_laptops_files_with_prometheus_beside_it():
    """Only Prometheus' address differs from the laptop's file; it listens on the app's own address.

    ノート PC のファイルと違うのは、Prometheus のアドレスだけ。
    Prometheus は、アプリ自身のアドレスでだけ待ち受ける。
    """
    local = (ROOT / "ops" / "grafana" / "provisioning" / "datasources" / "datasources.yml").read_text(
        encoding="utf-8"
    )
    grafana = app(
        [{"name": "GF_AUTH_ANONYMOUS_ENABLED", "value": "false"}], {"external": True, "targetPort": 3000}
    )

    here = monitoring.staging_datasources(local)
    change = monitoring.with_prometheus(grafana, "registry", "grafana.example.test")
    containers = change["properties"]["template"]["containers"]

    assert here.replace("http://localhost:9090", "http://prometheus:9090") == local and here != local
    assert [c["name"] for c in containers] == ["main", "prometheus"]
    assert "--web.listen-address=127.0.0.1:9090" in containers[1]["args"]
    assert {"name": "GF_SERVER_ROOT_URL", "value": "https://grafana.example.test/"} in containers[0]["env"]
    assert "GF_AUTH_ANONYMOUS_ENABLED=false" in monitoring.GRAFANA_SETTINGS
    assert "GF_SECURITY_ADMIN_PASSWORD=secretref:grafana-admin-password" in monitoring.GRAFANA_SETTINGS
    with pytest.raises(SystemExit):
        monitoring.staging_datasources("no address here")
