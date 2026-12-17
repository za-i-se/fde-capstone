"""What the pipeline runs for a push (scripts/ci_scope.py), and that the workflow acts on it.

push に対してパイプラインが何を動かすか（scripts/ci_scope.py）と、ワークフローがそれに従うこと。
"""

import importlib.util
import re
import subprocess
import sys
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parent.parent

_spec = importlib.util.spec_from_file_location("ci_scope", ROOT / "scripts" / "ci_scope.py")
ci_scope = importlib.util.module_from_spec(_spec)
sys.modules["ci_scope"] = ci_scope
_spec.loader.exec_module(ci_scope)

GATES = ("functional-gate", "security-gate", "quality-gate")


def test_change_of_listed_documents_only_needs_the_document_checks():
    """Decision records, Japanese copies, supplements, the README and the requirements matrix are documents.

    決定の記録、日本語版、補足、README、要件の対応表は、文書として扱う。
    """
    paths = [
        "docs/adr/0027-what-the-pipeline-runs.md",
        "docs/ja/plan/p1-design.ja.md",
        "docs/ja/vuln/playbook.ja.md",
        "docs/vuln/report.md",
        "docs/postmortems/2026-12-15-a-drill.md",
        "docs/images/architecture-prototype.svg",
        "docs/architecture.md",
        "docs/ja/architecture.ja.md",
        "docs/release-notes.md",
        "README.md",
        "docs/more/requirements.md",
        "docs/ja/requirements.ja.md",
    ]

    assert ci_scope.scope_of(paths) == ci_scope.DOCUMENTS


@pytest.mark.parametrize(
    "path",
    [
        "src/riskcopilot/config.py",
        "tests/test_ci_scope.py",
        "datagen/policies/pol-006.md",
        "datagen/policies/pol-006.ja.md",
        "docs/evidence/console-browser-check.ja.md",
        "docs/evidence/scoring-evaluation.json",
        "docs/evidence/console-browser-check.md",
        "docs/brief/brief.txt",
        "docs/new-folder/notes.md",
        ".github/workflows/ci.yml",
        "CHANGELOG.md",
        "uv.lock",
    ],
)
def test_one_path_outside_the_list_makes_the_change_code(path):
    """Markdown that is test input, evidence that code reads, and any unlisted place run every gate.

    テストの入力である Markdown、コードが読む証拠、一覧にない場所は、どれもすべてのゲートを動かす。
    """
    assert ci_scope.scope_of(["docs/adr/0001-python-fastapi.md", path]) == ci_scope.CODE


def test_empty_change_runs_every_gate():
    """A run started again by hand has nothing new; it still shows the gates.

    手でやり直した実行には新しい変更がない。それでもゲートを見せる。
    """
    assert ci_scope.scope_of([]) == ci_scope.CODE


def test_change_is_measured_from_the_nearest_commit_that_became_a_release():
    """Commits without a release (cancelled, failed, documents only) are passed over.

    リリースのない commit（取り消し、失敗、文書だけ）は、飛ばして探す。
    """
    ancestors = ["d" * 40, "c" * 40, "b" * 40, "a" * 40]

    assert ci_scope.last_release(ancestors, {"b" * 40, "a" * 40}) == "b" * 40
    assert ci_scope.last_release(ancestors, {"e" * 40}) is None


def _git(folder, *arguments):
    """Run git in a throwaway repository of the test.

    テスト用の使い捨てのリポジトリで git を実行する。
    """
    subprocess.run(  # noqa: S603 - fixed arguments, a temporary folder
        ["git", "-c", "user.name=test", "-c", "user.email=test@example.com", *arguments],  # noqa: S607
        cwd=folder,
        check=True,
        capture_output=True,
    )


@pytest.fixture
def history(tmp_path, monkeypatch):
    """A repository with a released commit, then a code commit, then a documents commit.

    Returns the hash of the released commit. The working directory is the repository.

    リリースされた commit、コードの commit、文書の commit が順に並ぶリポジトリ。

    リリースされた commit のハッシュを返す。作業ディレクトリは、このリポジトリになる。
    """
    (tmp_path / "src").mkdir()
    (tmp_path / "docs" / "adr").mkdir(parents=True)
    (tmp_path / "src" / "app.py").write_text("VALUE = 1\n")
    _git(tmp_path, "init", "-q")
    _git(tmp_path, "add", ".")
    _git(tmp_path, "commit", "-q", "-m", "released")
    released = subprocess.run(  # noqa: S603 - fixed arguments, a temporary folder
        ["git", "rev-parse", "HEAD"],  # noqa: S607
        cwd=tmp_path,
        check=True,
        capture_output=True,
        text=True,
    ).stdout.strip()
    (tmp_path / "src" / "app.py").write_text("VALUE = 2\n")
    _git(tmp_path, "commit", "-q", "-am", "code whose run was cancelled")
    (tmp_path / "docs" / "adr" / "0001.md").write_text("# A decision\n")
    _git(tmp_path, "add", ".")
    _git(tmp_path, "commit", "-q", "-m", "documents")
    monkeypatch.chdir(tmp_path)
    return released


def test_documents_pushed_after_code_without_a_release_still_run_every_gate(history, monkeypatch):
    """Against the commit before, the push looks like documents; from the release, the code counts.

    直前の commit からなら文書だけに見える。リリースから測るので、あいだのコードの変更が数に入る。
    """
    monkeypatch.setattr(ci_scope, "released_commits", lambda repository: {history})

    scope, reason = ci_scope.decide("push", "owner/name")

    assert scope == ci_scope.CODE
    assert "src/app.py" in reason


def test_documents_pushed_after_a_release_need_the_document_checks_only(history, monkeypatch):
    """When the code commit did become a release, the documents commit after it is documents.

    コードの commit がリリースになっていれば、そのあとの文書の commit は、文書として扱う。
    """
    middle = ci_scope.ancestors_of_head()[0]
    monkeypatch.setattr(ci_scope, "released_commits", lambda repository: {history, middle})

    scope, _ = ci_scope.decide("push", "owner/name")

    assert scope == ci_scope.DOCUMENTS


def test_file_moved_from_the_code_into_a_documents_folder_is_seen_as_code(history, monkeypatch):
    """A rename shows the place the file left, so it cannot pass as a change of documents.

    名前の変更では、ファイルが出ていった場所も見える。だから、文書の変更としては通らない。
    """
    head = subprocess.run(  # noqa: S603 - fixed arguments, a temporary folder
        ["git", "rev-parse", "HEAD"],  # noqa: S607
        check=True,
        capture_output=True,
        text=True,
    ).stdout.strip()
    _git(Path.cwd(), "mv", "src/app.py", "docs/adr/app.md")
    _git(Path.cwd(), "commit", "-q", "-m", "moved")
    monkeypatch.setattr(ci_scope, "released_commits", lambda repository: {head})

    assert sorted(ci_scope.changed_since(head)) == ["docs/adr/app.md", "src/app.py"]
    assert ci_scope.decide("push", "owner/name")[0] == ci_scope.CODE


def test_every_gate_runs_when_the_answer_cannot_be_found(history, monkeypatch):
    """Not a push, no earlier release, or a command that fails: all of them mean "code".

    push ではない、前のリリースがない、コマンドが失敗した: どれも "code" にする。
    """

    def fails(repository):
        """Stand in for a lookup that cannot reach the service.

        サービスに届かない問い合わせの代わり。
        """
        raise subprocess.CalledProcessError(1, "gh")

    assert ci_scope.decide("pull_request", "owner/name")[0] == ci_scope.CODE
    monkeypatch.setattr(ci_scope, "released_commits", lambda repository: set())
    assert ci_scope.decide("push", "owner/name")[0] == ci_scope.CODE
    monkeypatch.setattr(ci_scope, "released_commits", fails)
    assert ci_scope.decide("push", "owner/name")[0] == ci_scope.CODE


def test_decision_reaches_the_workflow_as_an_output(history, monkeypatch, tmp_path):
    """The script writes `scope=...` where the workflow reads step outputs.

    スクリプトは、ワークフローがステップの出力を読む場所に `scope=...` を書く。
    """
    output = tmp_path / "output.txt"
    monkeypatch.setenv("GITHUB_EVENT_NAME", "push")
    monkeypatch.setenv("GITHUB_REPOSITORY", "owner/name")
    monkeypatch.setenv("GITHUB_OUTPUT", str(output))
    monkeypatch.delenv("GITHUB_STEP_SUMMARY", raising=False)
    monkeypatch.setattr(ci_scope, "released_commits", lambda repository: {ci_scope.ancestors_of_head()[0]})

    assert ci_scope.main() == 0
    assert output.read_text() == "scope=documents\n"


def test_workflow_runs_the_gates_for_code_and_builds_a_release_only_behind_all_three():
    """Each gate waits for the scope and runs for "code"; the release still needs every gate.

    どのゲートも範囲の決定を待ち、"code" のときに動く。リリースには、いまも3つのゲートすべてが要る。
    """
    workflow = yaml.safe_load((ROOT / ".github" / "workflows" / "ci.yml").read_text())
    jobs = workflow["jobs"]

    for gate in GATES:
        assert jobs[gate]["needs"] == "scope"
        assert jobs[gate]["if"] == "needs.scope.outputs.scope == 'code'"
    assert set(GATES) <= set(jobs["release"]["needs"])
    assert "always()" not in str(jobs["release"].get("if", ""))


def test_security_gate_hands_the_hostile_files_to_the_system_and_keeps_what_it_found():
    """The attack pack runs in the security gate after the security tests; its result is kept as an artifact.

    Its output goes to the runner's temporary folder: the evidence in the repository is not overwritten.

    attack pack は、セキュリティのテストのあとに、セキュリティのゲートで動き、その結果を artifact として残す。
    出力は、ランナーの一時フォルダーに書く。リポジトリの証拠は上書きしない。
    """
    workflow = yaml.safe_load((ROOT / ".github" / "workflows" / "ci.yml").read_text(encoding="utf-8"))
    steps = workflow["jobs"]["security-gate"]["steps"]
    runs = [step.get("run", "") for step in steps]
    pack = next(i for i, run in enumerate(runs) if "scripts.attack_pack_evidence" in run)
    kept = steps[pack + 1]

    assert pack > runs.index("uv run pytest -m security")
    assert "$RUNNER_TEMP/attack-pack.json" in runs[pack]
    assert "docs/evidence" not in runs[pack]
    assert kept["uses"].startswith("actions/upload-artifact@")
    assert kept["with"]["path"] == "${{ runner.temp }}/attack-pack.json"
    assert kept["if"] == "${{ !cancelled() }}"


def test_workflow_stops_an_older_run_of_the_same_branch_but_never_a_gate_demonstration():
    """A newer push replaces the run before it; the `gate-demo/*` runs are evidence and are kept.

    新しい push は、前の実行に取って代わる。`gate-demo/*` の実行は証拠なので、止めない。
    """
    workflow = yaml.safe_load((ROOT / ".github" / "workflows" / "ci.yml").read_text())
    concurrency = workflow["concurrency"]

    assert "github.ref" in concurrency["group"]
    assert concurrency["cancel-in-progress"] == "${{ !startsWith(github.ref, 'refs/heads/gate-demo/') }}"


def test_document_checks_of_the_scope_job_are_the_secret_scan_and_the_requirements_matrix():
    """Documents are scanned for secrets and the matrix is checked, and only on the documents path.

    文書にもシークレットのスキャンをかけ、対応表を検査する。どちらも、文書の道でだけ動かす。
    """
    workflow = yaml.safe_load((ROOT / ".github" / "workflows" / "ci.yml").read_text())
    steps = workflow["jobs"]["scope"]["steps"]
    condition = "steps.decide.outputs.scope == 'documents'"
    on_documents = [step["run"] for step in steps if step.get("if") == condition]

    assert on_documents == ["make scan-secrets", "python3 scripts/check_requirements.py"]


def test_pipeline_gives_compose_every_value_the_compose_file_requires():
    """Compose refuses the whole file when one required variable is missing, whichever service it belongs to.

    So every variable compose.yaml marks as required must be set where the pipeline calls Compose.

    Compose は、必須の変数が1つでも欠けていると、それがどのサービスのものでも、ファイル全体を断る。

    だから、compose.yaml が必須としている変数は、pipeline が Compose を呼ぶ場所で、
    すべて設定されていなければならない。
    """
    root = Path(__file__).resolve().parent.parent
    required = set(re.findall(r"\$\{([A-Z_]+):\?", (root / "compose.yaml").read_text(encoding="utf-8")))
    workflow = yaml.safe_load((root / ".github" / "workflows" / "ci.yml").read_text(encoding="utf-8"))
    action = yaml.safe_load(
        (root / ".github" / "actions" / "setup" / "action.yml").read_text(encoding="utf-8")
    )
    given = set(workflow.get("env", {}))
    for step in action["runs"]["steps"]:
        if "docker compose" in step.get("run", ""):
            given |= set(step.get("env", {}))

    assert len(required) >= 4
    assert required <= given, sorted(required - given)


def test_the_ids_azure_is_asked_with_are_secrets_so_that_no_log_of_a_public_repository_shows_them():
    """The login steps read the three IDs from secrets; no variable of that kind is left in the workflow.

    A variable is printed in the log of every run; in a public repository everybody reads the logs.

    ログインの手順は、3つの ID をシークレットから読む。その種類の変数は、ワークフローに残っていない。
    変数は、実行のたびにログに表示される。公開のリポジトリでは、ログは誰でも読める。
    """
    text = (ROOT / ".github" / "workflows" / "ci.yml").read_text(encoding="utf-8")
    workflow = yaml.safe_load(text)
    logins = [
        step["with"]
        for job in workflow["jobs"].values()
        for step in job["steps"]
        if str(step.get("uses", "")).startswith("azure/login@")
    ]

    assert len(logins) == 2
    for given in logins:
        assert given == {
            "client-id": "${{ secrets.AZURE_CLIENT_ID }}",
            "tenant-id": "${{ secrets.AZURE_TENANT_ID }}",
            "subscription-id": "${{ secrets.AZURE_SUBSCRIPTION_ID }}",
        }
    assert not re.search(r"vars\.AZURE_(CLIENT|TENANT|SUBSCRIPTION)_ID", text)
