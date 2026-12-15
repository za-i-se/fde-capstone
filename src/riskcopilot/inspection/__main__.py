"""Inspect a file, a folder or a zip archive from the command line.

    uv run python -m riskcopilot.inspection path [--out report.json]

Prints what would be stopped and why. Ends with status 1 when a file was refused or a row was
stopped, so that a script can refuse to go on; 0 when everything would enter. Suspected fraud does
not change the status: raising an alert is what the system is for, not a reason to shut a file out.

コマンドラインから、ファイル・フォルダー・zip アーカイブを調べる。

何をなぜ止めるかを表示する。ファイルを断ったか、行を止めたときは、状態 1 で終わる（スクリプトが先へ
進まないようにできる）。すべてが入るなら 0。不正の疑いは、状態を変えない: alert を出すのはシステムの
仕事であって、ファイルを締め出す理由ではない。
"""

import argparse
import json
import sys
from pathlib import Path

from riskcopilot.inspection.report import inspect, render, summary


def main() -> int:
    """Run the inspection named on the command line. / コマンドラインで指定された確認を実行する。"""
    parser = argparse.ArgumentParser(
        description="Inspect a file somebody hands over. Nothing is run or stored."
    )
    parser.add_argument("path", type=Path, help="a file, a folder or a zip archive")
    parser.add_argument("--out", type=Path, help="also write the report as JSON to this file")
    arguments = parser.parse_args()
    if not arguments.path.exists():
        sys.stderr.write(f"No such file or folder: {arguments.path}\n")
        return 2
    reports = inspect(arguments.path)
    sys.stdout.write(render(reports) + "\n")
    result = summary(reports)
    if arguments.out:
        arguments.out.write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
        sys.stdout.write(f"Report written to {arguments.out}\n")
    return 1 if result["verdict"] == "stopped" else 0


if __name__ == "__main__":
    sys.exit(main())
