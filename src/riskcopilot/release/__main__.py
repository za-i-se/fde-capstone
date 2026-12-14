"""Command line for release manifests.

    uv run python -m riskcopilot.release show                      # what this code is made of
    uv run python -m riskcopilot.release build --commit <sha> --out release-manifest.json
    uv run python -m riskcopilot.release verify release-manifest.json [--database]

`verify` ends with status 1 and lists the differences when this code (and, with --database, the
database) is not what the manifest says.

リリースの一覧のコマンドライン。

`verify` は、このコード（--database を付けると、データベースも）が一覧と違うとき、違いを並べて、
終了コード 1 で終わる。
"""

import argparse
import json
import logging
import sys
from pathlib import Path

import psycopg

from riskcopilot.config import get_settings
from riskcopilot.db.connection import app_conninfo
from riskcopilot.release.manifest import build, components, database_differences, differences, load

logger = logging.getLogger("riskcopilot.release")


def main() -> int:
    """Run one command; 0 when everything agrees. / コマンドを1つ実行する。すべて合っていれば 0。"""
    parser = argparse.ArgumentParser(description="Release manifests: what a release is made of.")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("show", help="print what this code is made of")
    make = commands.add_parser("build", help="write the manifest of a release")
    make.add_argument("--commit", required=True)
    make.add_argument("--image", default="")
    make.add_argument("--gate", action="append", default=[], metavar="NAME=RUN", help="a gate that passed")
    make.add_argument("--out", type=Path, required=True)
    check = commands.add_parser("verify", help="compare this code with a manifest")
    check.add_argument("manifest", type=Path)
    check.add_argument("--database", action="store_true", help="compare the database as well")
    args = parser.parse_args()

    logging.basicConfig(level=logging.INFO, format="%(message)s")
    settings = get_settings()
    if args.command == "show":
        logger.info(json.dumps(components(settings), indent=2))
        return 0
    if args.command == "build":
        gates = dict(item.split("=", 1) for item in args.gate)
        manifest = build(settings, args.commit, args.image, gates)
        args.out.write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
        logger.info("wrote %s for commit %s", args.out, args.commit)
        return 0
    manifest = load(args.manifest)
    found = differences(manifest, components(settings))
    if args.database:
        with psycopg.connect(app_conninfo(settings)) as connection:
            found += database_differences(connection, manifest)
    for line in found:
        logger.info("DIFFERENT %s", line)
    logger.info("%s: commit %s", "MISMATCH" if found else "MATCH", manifest.get("commit", "unknown"))
    return 1 if found else 0


if __name__ == "__main__":
    sys.exit(main())
