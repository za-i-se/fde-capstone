"""The test report of the evidence pack counts what pytest wrote (scripts/test_report.py).

証拠一式のテストの報告書は、pytest が書いたものを数える（scripts/test_report.py）。
"""

from scripts import test_report

JUNIT = """<?xml version="1.0"?>
<testsuites><testsuite name="pytest" tests="5">
  <testcase classname="tests.scoring.test_scoring" name="test_one" time="0.5"/>
  <testcase classname="tests.scoring.test_scoring" name="test_two" time="1.5"><failure/></testcase>
  <testcase classname="tests.api.test_api" name="test_three" time="2.0"><skipped/></testcase>
  <testcase classname="tests.api.test_api" name="test_four" time="0.0"><error message="setup"/></testcase>
  <testcase classname="tests.api.test_api" name="test_five" time="1.0"/>
</testsuite></testsuites>"""


def test_outcomes_are_counted_in_all_and_for_each_test_file():
    """Five tests: two passed, one failed, one ended in an error, one was skipped and is named.

    5件のテスト: 2件が通り、1件が失敗し、1件がエラーで終わり、1件が飛ばされて、その名前が残る。
    """
    found = test_report.summary_of(JUNIT)

    assert {key: found[key] for key in ("tests", "passed", "failed", "errors", "skipped")} == {
        "tests": 5,
        "passed": 2,
        "failed": 1,
        "errors": 1,
        "skipped": 1,
    }
    assert found["seconds"] == 5
    assert found["files"]["tests/scoring/test_scoring.py"] == {"tests": 2, "passed": 1, "failed": 1}
    assert found["skipped_tests"] == ["tests/api/test_api.py::test_three"]


def test_report_lists_every_gate_with_its_files_and_a_total():
    """The report has a row for each gate, a row for all of them, and each gate's files with links.

    報告書には、ゲートごとの行、全体の行、ゲートごとのテストのファイル（リンクつき）がある。
    """
    found = test_report.summary_of(JUNIT)
    report = test_report.report_of([("Functional gate", found), ("Security gate", found)], "abc1234", "today")

    assert "on commit `abc1234`" in report
    assert "| Functional gate | 5 | 2 | 1 | 1 | 1 | 5 |" in report
    assert "| **All** | **10** | **4** | **2** | **2** | **2** | **10** |" in report
    assert "| [tests/api/test_api.py](../../tests/api/test_api.py) | 3 | 1 | 0 | 1 | 1 |" in report
    assert "- `tests/api/test_api.py::test_three`" in report


def test_gates_of_the_report_are_those_of_the_pipeline():
    """The three marker expressions are the ones the workflow runs.

    3つのマーカーの式は、ワークフローが実行するものと同じ。
    """
    workflow = (test_report.ROOT / ".github" / "workflows" / "ci.yml").read_text()

    for _, expression in test_report.GATES:
        assert f'pytest -m "{expression}"' in workflow or f"pytest -m {expression}" in workflow
