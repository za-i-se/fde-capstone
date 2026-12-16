"""The requirements matrix must stay in step with the brief (see docs/more/requirements.md).

要件の対応表は課題文と食い違ってはいけない（docs/more/requirements.md を参照）。
"""

import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def test_requirements_matrix_matches_the_brief():
    """Run the checker script; any mismatch with the brief fails the test suite, and so CI.

    検査スクリプトを実行する。課題文と食い違いが1つでもあれば、テスト（つまり CI）が失敗する。
    """
    result = subprocess.run(  # noqa: S603 - fixed arguments, no user input
        [sys.executable, str(ROOT / "scripts" / "check_requirements.py")],
        capture_output=True,
        text=True,
    )

    assert result.returncode == 0, result.stdout
