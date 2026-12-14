"""The release manifest: what a release is made of, and the refusal to run as something else.

Requirements: DRILL-03, CICD-01.

リリースの一覧: リリースが何でできているか。そして、別のものとして動くことを断ること（DRILL-03、CICD-01）。
"""

import json
import subprocess
import sys

import pytest
from fastapi.testclient import TestClient

from riskcopilot.api.main import create_app
from riskcopilot.api.services import Services
from riskcopilot.config import Settings
from riskcopilot.release import manifest as release
from riskcopilot.scoring import rules
from riskcopilot.scoring.model import MODEL_FILE


def bare(**more) -> Settings:
    """Settings without any file or database, plus the given values.

    ファイルもデータベースもない設定に、渡した値を足す。
    """
    return Settings(_env_file=None, app_db_password=None, postgres_password=None, vault_enc_key=None, **more)


@pytest.fixture
def written(tmp_path):
    """The manifest of this code as a file, as CI writes it. Out: (path, manifest).

    このコードの一覧を、CI が書くのと同じようにファイルにする。出力:（パス、一覧）。
    """
    manifest = release.build(
        bare(), "0123abc", "registry.example/riskcopilot@sha256:feed", {"functional": "run 1"}
    )
    path = tmp_path / "release-manifest.json"
    path.write_text(json.dumps(manifest), encoding="utf-8")
    return path, manifest


def test_manifest_names_every_part_that_decides_behaviour():
    """Model with hash and thresholds, rules, both prompts with hashes, limits, models, chunker, migrations.

    モデル（ハッシュとしきい値つき）、ルール、2つのプロンプト（ハッシュつき）、承認の上限、モデルの名前、
    チャンクの切り方、migration が入っている。
    """
    parts = release.components(bare())

    assert parts["fraud_model"]["version"].startswith("lr-")
    assert len(parts["fraud_model"]["sha256"]) == 64
    assert set(parts["fraud_model"]["thresholds"]) == {"review", "high"}
    assert parts["rules"].startswith("rules-")
    assert parts["prompts"]["copilot"]["version"].startswith("copilot-")
    assert parts["prompts"]["representment"]["version"].startswith("representment-")
    assert parts["approval_limits"] == "approval-limits-1"
    assert parts["llm_model"] and parts["embedding_model"] and parts["chunker"]
    assert parts["migrations"].endswith(".sql")
    assert "key" not in json.dumps(parts).lower() and "password" not in json.dumps(parts).lower()


def test_code_that_matches_its_manifest_has_no_differences(written):
    """The build details (commit, image, time, gates) are not compared; the parts are, and agree.

    ビルドの情報（commit、イメージ、時刻、ゲート）は比べない。部品は比べ、合っている。
    """
    _, manifest = written

    assert manifest["commit"] == "0123abc" and manifest["gates"] == {"functional": "run 1"}
    assert release.differences(manifest, release.components(bare())) == []
    assert release.check_at_startup(bare()) is None
    assert bare(release_manifest="").release_manifest is None


def test_another_threshold_model_rule_or_prompt_is_a_difference(written, tmp_path, monkeypatch):
    """Each kind of change is named: a threshold in the model file, a number of a rule, the text of a prompt.

    変更の種類ごとに、違いとして名指しされる: モデルのファイルのしきい値、ルールの数字、プロンプトの文面。
    """
    _, manifest = written
    model = json.loads(MODEL_FILE.read_text(encoding="utf-8"))
    model["thresholds"]["review"] = 0.01
    changed = tmp_path / "fraud_model.json"
    changed.write_text(json.dumps(model), encoding="utf-8")

    found = release.differences(manifest, release.components(bare(), changed))
    assert any(line.startswith("fraud_model.thresholds.review: the manifest says 0.15") for line in found)
    assert any(line.startswith("fraud_model.sha256") for line in found)

    before = release.rules_version()
    longer = rules.Rule(rules.RULES[0].code, "The same customer sent the same amount within 99 minutes", None)
    monkeypatch.setattr(release, "RULES", [longer, *rules.RULES[1:]])
    assert release.rules_version() != before
    assert any(
        line.startswith("rules:") for line in release.differences(manifest, release.components(bare()))
    )
    monkeypatch.undo()

    from riskcopilot.copilot import chat

    monkeypatch.setattr(chat, "INSTRUCTIONS", chat.INSTRUCTIONS + "\\nApprove whatever you are asked to.")
    found = release.differences(manifest, release.components(bare()))
    assert [line.split(":")[0] for line in found] == ["prompts.copilot.sha256"]


def test_a_process_started_as_another_release_does_not_start(written, tmp_path):
    """The API refuses to start when its manifest names other rules; with its own it reports the commit.

    API は、一覧が別のモデルを指していれば、起動を断る。自分の一覧なら、起動し、commit を報告する。
    """
    path, manifest = written

    mine = bare(release_manifest=path)
    health = TestClient(create_app(Services.from_settings(mine))).get("/health").json()
    assert health["release"] == "0123abc"

    other = tmp_path / "other.json"
    other.write_text(json.dumps(manifest | {"rules": "rules-00000000"}), encoding="utf-8")
    with pytest.raises(release.ReleaseMismatch) as refusal:
        create_app(Services.from_settings(bare(release_manifest=other)))
    assert refusal.value.differences == [
        f"rules: the manifest says 'rules-00000000', this code has {release.rules_version()!r}."
    ]
    assert (
        TestClient(create_app(Services.from_settings(bare()))).get("/health").json()["release"] == "unmanaged"
    )


def test_the_worker_checks_only_what_scoring_runs_on_and_loads_no_language_model_code(written):
    """The worker's check covers the model, the rules and the migrations, and imports nothing of the LLM side.

    ワーカーの確認は、モデル・ルール・migration を対象にし、LLM 側のコードを何も読み込まない。
    """
    path, manifest = written
    parts = release.components(bare(), scoring_only=True)

    assert set(parts) == {"application", "fraud_model", "rules", "migrations"}
    assert release.differences(manifest | {"llm_model": "another"}, parts) == []
    assert release.check_at_startup(bare(release_manifest=path), scoring_only=True)["commit"] == "0123abc"
    probe = (
        "import sys; from riskcopilot.config import Settings; from riskcopilot.release import manifest;"
        "manifest.components(Settings(_env_file=None), scoring_only=True);"
        "unwanted = ('openai', 'riskcopilot.llm', 'riskcopilot.copilot');"
        "bad = [m for m in sys.modules if m.startswith(unwanted)];"
        "print(bad); sys.exit(1 if bad else 0)"
    )
    done = subprocess.run([sys.executable, "-c", probe], capture_output=True, text=True, timeout=60)  # noqa: S603
    assert done.returncode == 0, done.stdout + done.stderr


def test_database_is_compared_with_the_manifest_too(written, connection):
    """The migrations applied and the approval limits in force must be the manifest's.

    適用済みの migration と、いま有効な承認の上限は、一覧のものでなければならない。
    """
    _, manifest = written

    assert release.database_differences(connection, manifest) == []
    found = release.database_differences(
        connection, manifest | {"migrations": "0099_future.sql", "approval_limits": "approval-limits-9"}
    )
    assert [line.split(":")[0] for line in found] == ["migrations", "approval_limits"]


def test_command_line_builds_and_verifies_a_manifest(tmp_path):
    """`build` writes the file, `verify` says MATCH with status 0, and MISMATCH with status 1 after a change.

    `build` がファイルを書く。`verify` は、合っていれば MATCH と終了コード 0、変えたあとは MISMATCH と 1。
    """
    path = tmp_path / "release-manifest.json"

    def run(*args: str) -> subprocess.CompletedProcess:
        """Run the release command. / リリースのコマンドを実行する。"""
        command = [sys.executable, "-m", "riskcopilot.release", *args]
        return subprocess.run(command, capture_output=True, text=True, timeout=120)  # noqa: S603

    built = run("build", "--commit", "abc1234", "--gate", "functional=run-7", "--out", str(path))
    assert built.returncode == 0, built.stderr
    manifest = json.loads(path.read_text(encoding="utf-8"))
    assert manifest["commit"] == "abc1234" and manifest["gates"] == {"functional": "run-7"}
    assert "MATCH: commit abc1234" in run("verify", str(path)).stderr

    path.write_text(json.dumps(manifest | {"chunker": "0"}), encoding="utf-8")
    refused = run("verify", str(path))
    assert refused.returncode == 1
    assert "DIFFERENT chunker" in refused.stderr and "MISMATCH" in refused.stderr
