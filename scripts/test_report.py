"""Run the tests of each gate and write the test report of the evidence pack.

    uv run python -m scripts.test_report            (or `make test-report`; about nine minutes)

The three gates are run one after the other with the same commands the pipeline uses, each
writing a JUnit file. The report (docs/evidence/test-report.md) says, for each gate and for each
test file, how many tests there are and how many passed, failed, ended in an error or were
skipped, with the commit they were run on. A skipped test is named: locally a test is skipped
when the service it needs is not running, and the pipeline does not allow that.

ゲートごとにテストを実行し、証拠一式に入れるテストの報告書を書く。

3つのゲートを、パイプラインと同じコマンドで順に実行する。それぞれ JUnit のファイルを書く。
報告書（docs/evidence/test-report.md）には、ゲートごと・テストのファイルごとに、テストの数と、通った数・
失敗した数・エラーで終わった数・飛ばした数を、実行した commit と一緒に書く。飛ばしたテストは名前を挙げる:
手元では、必要なサービスが動いていないとテストは飛ばされる。パイプラインは、それを許さない。
"""

from __future__ import annotations

import argparse
import subprocess
import sys
import tempfile
from collections import Counter
from datetime import UTC, datetime
from pathlib import Path
from xml.etree import ElementTree

ROOT = Path(__file__).resolve().parent.parent
REPORT = ROOT / "docs" / "evidence" / "test-report.md"

# The gates and the marker expression that selects each one's tests, as in .github/workflows/ci.yml.
# ゲートと、それぞれのテストを選ぶマーカーの式。.github/workflows/ci.yml と同じ。
GATES = (
    ("Functional gate", "not security and not quality"),
    ("Security gate", "security"),
    ("Quality gate", "quality"),
)
OUTCOMES = ("passed", "failed", "errors", "skipped")


def summary_of(junit: str) -> dict:
    """Count the tests of one JUnit file by outcome, in all and for each test file.

    Out: {"tests", "passed", "failed", "errors", "skipped", "seconds", "files": {file: counts},
    "skipped_tests": [names]}.

    JUnit のファイル1つについて、テストを結果ごとに数える。全体と、テストのファイルごとに。
    """
    root = ElementTree.fromstring(junit)  # noqa: S314 - written by pytest a moment ago
    total: Counter = Counter()
    files: dict[str, Counter] = {}
    skipped, seconds = [], 0.0
    for case in root.iter("testcase"):
        file = case.get("classname", "").replace(".", "/") + ".py"
        outcome = "passed"
        for child in case:
            if child.tag in ("failure", "error", "skipped"):
                outcome = {"failure": "failed", "error": "errors", "skipped": "skipped"}[child.tag]
                break
        if outcome == "skipped":
            skipped.append(f"{file}::{case.get('name')}")
        seconds += float(case.get("time", 0))
        for counts in (total, files.setdefault(file, Counter())):
            counts["tests"] += 1
            counts[outcome] += 1
    result = {name: total[name] for name in ("tests", *OUTCOMES)}
    result["seconds"] = round(seconds)
    result["files"] = {file: dict(counts) for file, counts in sorted(files.items())}
    result["skipped_tests"] = skipped
    return result


def report_of(gates: list[tuple[str, dict]], commit: str, when: str) -> str:
    """The report as Markdown: one table of the gates, then one table of test files for each gate.

    報告書を Markdown で作る: ゲートの表が1つ、そのあとに、ゲートごとのテストのファイルの表。
    """
    lines = [
        "# Test report",
        "",
        f"Written by `make test-report` on {when}, on commit `{commit}`. The three gates were run one after "
        "the other on one machine, with the commands the pipeline uses "
        "([ci.yml](../../.github/workflows/ci.yml)). Which test belongs to which gate is decided in "
        "[tests/conftest.py](../../tests/conftest.py).",
        "",
        "| Gate | Tests | Passed | Failed | Errors | Skipped | Seconds |",
        "|---|---|---|---|---|---|---|",
    ]
    for name, found in gates:
        lines.append(
            f"| {name} | {found['tests']} | {found['passed']} | {found['failed']} | {found['errors']} | "
            f"{found['skipped']} | {found['seconds']} |"
        )
    everything = Counter()
    for _, found in gates:
        everything.update({key: found[key] for key in ("tests", *OUTCOMES, "seconds")})
    lines.append(
        f"| **All** | **{everything['tests']}** | **{everything['passed']}** | **{everything['failed']}** | "
        f"**{everything['errors']}** | **{everything['skipped']}** | **{everything['seconds']}** |"
    )
    for name, found in gates:
        lines += [
            "",
            f"## {name}",
            "",
            "| Test file | Tests | Passed | Failed | Errors | Skipped |",
            "|---|---|---|---|---|---|",
        ]
        for file, counts in found["files"].items():
            cells = " | ".join(str(counts.get(key, 0)) for key in ("tests", *OUTCOMES))
            lines.append(f"| [{file}](../../{file}) | {cells} |")
        if found["skipped_tests"]:
            lines += ["", "Skipped:", ""] + [f"- `{test}`" for test in found["skipped_tests"]]
    return "\n".join(lines) + "\n"


def run_gate(expression: str, junit: Path) -> None:
    """Run the tests one marker expression selects and write their JUnit file.

    マーカーの式が選ぶテストを実行し、JUnit のファイルを書く。
    """
    command = [
        sys.executable,
        "-m",
        "pytest",
        "-m",
        expression,
        f"--junitxml={junit}",
        "-p",
        "no:cacheprovider",
    ]
    subprocess.run(command, cwd=ROOT, check=False)  # noqa: S603 - this interpreter, fixed arguments


def main() -> int:
    """Run the three gates, write the report, and end with 1 when a test failed or ended in an error.

    3つのゲートを実行し、報告書を書く。失敗かエラーのテストがあれば、1 で終わる。
    """
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--out", type=Path, default=REPORT)
    arguments = parser.parse_args()
    commit = subprocess.run(  # noqa: S603 - fixed arguments
        ["git", "rev-parse", "--short", "HEAD"],  # noqa: S607
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=True,
    ).stdout.strip()
    gates = []
    with tempfile.TemporaryDirectory() as temporary:
        for number, (name, expression) in enumerate(GATES):
            junit = Path(temporary) / f"gate-{number}.xml"
            run_gate(expression, junit)
            gates.append((name, summary_of(junit.read_text(encoding="utf-8"))))
    when = datetime.now(UTC).strftime("%Y-%m-%d %H:%M UTC")
    arguments.out.write_text(report_of(gates, commit, when), encoding="utf-8")
    return 1 if any(found["failed"] or found["errors"] for _, found in gates) else 0


if __name__ == "__main__":
    sys.exit(main())
