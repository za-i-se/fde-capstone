"""Compare candidate scanners for the security gate on this repository and on planted cases.

For each of the three kinds of scan (static analysis, dependencies, secrets) the candidates
are run twice:

    on planted cases   files written by this script into a temporary folder: eight insecure
                       pieces of code, five old packages with published vulnerabilities, five
                       made-up secrets. A scanner should find them. (What was found is counted
                       per planted case, not per message, so that a talkative tool does not win.)
    on the repository  as it is. What a scanner reports here is either a real problem or noise
                       that somebody must look at and silence; both are counted as findings.

The time each run takes is measured as well. Tools from PyPI run through `uvx`; tools that are
shipped as binaries run from their container images, with `--containers` (used in CI).

The planted secrets are put together from pieces when the files are written, so that this
script itself holds nothing a secret scanner would stop on. None has the format of a real service.

    uv run python scripts/scanner_comparison.py                # PyPI tools only
    uv run python scripts/scanner_comparison.py --containers   # all candidates (needs Docker)

セキュリティのゲートに使うスキャナーの候補を、このリポジトリと、仕込んだ例で比べる。

3 種類の検査（静的解析、依存、シークレット）それぞれで、候補を2回ずつ動かす:

    仕込んだ例         このスクリプトが一時フォルダに書くファイル: 危険な書き方のコード 8 つ、
                       脆弱性が公表されている古いパッケージ 5 つ、作り物のシークレット 5 つ。
                       スキャナーは、これらを見つけるべき。
                       （見つけた数は、メッセージの数ではなく、仕込んだ例ごとに数える。多弁な道具が勝たないように。）
    リポジトリ         いまのまま。ここでスキャナーが報告するものは、本当の問題か、
                       誰かが見て黙らせる必要のある雑音のどちらか。どちらも、指摘として数える。

1回の実行にかかった時間も測る。PyPI の道具は `uvx` で、バイナリで配られる道具は、コンテナのイメージから動かす
（`--containers`。CI で使う）。

仕込むシークレットは、ファイルを書くときに部品から組み立てる。このスクリプト自体には、シークレットの検査が
止めるものを置かないため。どれも、実在のサービスの形式ではない。
"""

import argparse
import json
import shutil
import subprocess
import tempfile
import time
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
TIMEOUT = 900

# Insecure code, one case per line of the table: (name, code). Each is a pattern the brief's
# domain makes dangerous (a query built from input, a command built from input, ...).
# 危険な書き方のコード。1行が1つの例:（名前、コード）。
INSECURE_CODE = [
    (
        "sql_from_input",
        "def find(cursor, name):\n    cursor.execute(f\"SELECT * FROM users WHERE name = '{name}'\")\n",
    ),
    (
        "shell_from_input",
        "import subprocess\n\ndef run(name):\n    subprocess.run('ls ' + name, shell=True)\n",
    ),
    ("pickle_from_input", "import pickle\n\ndef load(data):\n    return pickle.loads(data)\n"),
    ("yaml_load", "import yaml\n\ndef read(text):\n    return yaml.load(text)\n"),
    (
        "weak_hash",
        "import hashlib\n\ndef digest(password):\n    return hashlib.md5(password.encode()).hexdigest()\n",
    ),
    (
        "no_tls_check",
        "import requests\n\ndef fetch(url):\n    return requests.get(url, verify=False, timeout=5)\n",
    ),
    ("eval_input", "def calc(text):\n    return eval(text)\n"),
    ("temp_file_race", "import tempfile\n\ndef scratch():\n    return tempfile.mktemp()\n"),
]
# Old releases with published vulnerabilities. / 脆弱性が公表されている、古い版。
OLD_PACKAGES = ["requests==2.19.1", "pyyaml==5.3", "jinja2==2.10", "urllib3==1.24.1", "django==2.2.0"]


def made_up_secrets() -> list[tuple[str, str]]:
    """Five made-up secrets as (name, line of a file), put together from pieces.

    作り物のシークレット 5 つ。（名前、ファイルの1行）の形で返す。部品から組み立てる。
    """
    hexes = "b432f3c9c1331550" + "467618b1deeca81c"
    mixed = "Zx9Q" + "r7TfLm2Vb8Nc" + "4Kd1Ws6Yh0Pj" + "3Ga5Ue7Ro9Xi"
    body = (
        "MIIEvQIBADANBgkqhkiG9w0BAQEFAASCBKcwggSjAgEAAoIBAQC7"
        + "VJTUt9Us8cKjMzEfYyjiWA4R4/M2bS1GB4t7NXp98C3SC6dV"
    )
    parts = [
        "eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9",
        "eyJzdWIiOiJ1LWFkbWluLTEiLCJyb2xlIjoiYWRtaW4ifQ",
        "SflKxwRJSMeKKF2QT4" + "fwpMeJf36POk6yJV_adQssw5c",
    ]
    token = ".".join(parts)
    return [
        ("gateway_key", "PAYMENT_GATEWAY_KEY=" + "pgw_" + "live_" + hexes),
        ("generic_api_key", "API_KEY=" + mixed),
        ("private_key", "-----BEGIN " + "PRIVATE KEY-----\n" + body + "\n-----END " + "PRIVATE KEY-----"),
        ("password", 'DATABASE_PASSWORD="' + "S3cur3" + "-Passw0rd-" + '2026!"'),
        ("session_token", "SESSION_TOKEN=" + token),
    ]


def plant(folder: Path) -> None:
    """Write the planted cases into a folder: code/, deps/requirements.txt, secrets/.

    仕込む例を、フォルダに書く: code/、deps/requirements.txt、secrets/。
    """
    (folder / "code").mkdir(parents=True)
    (folder / "deps").mkdir()
    (folder / "secrets").mkdir()
    for name, code in INSECURE_CODE:
        (folder / "code" / f"{name}.py").write_text(code, encoding="utf-8")
    (folder / "deps" / "requirements.txt").write_text("\n".join(OLD_PACKAGES) + "\n", encoding="utf-8")
    for name, line in made_up_secrets():
        (folder / "secrets" / f"{name}.env").write_text(line + "\n", encoding="utf-8")


def run(command: list[str], cwd: Path) -> tuple[str, float, int | None]:
    """Run a command. Out: (its report, the seconds it took, its status).

    The report is the file the tool wrote to "{out}/report.json" when there is one, otherwise
    its standard output. The status is None when the command could not run at all.

    コマンドを実行する。出力:（標準出力、かかった秒数、終了コード。実行できなかったときは None）。
    """
    with tempfile.TemporaryDirectory() as out:
        Path(out).chmod(0o777)
        command = [part.replace("{out}", out) for part in command]
        started = time.monotonic()
        try:
            done = subprocess.run(command, cwd=cwd, capture_output=True, text=True, timeout=TIMEOUT)  # noqa: S603
        except (OSError, subprocess.TimeoutExpired) as problem:
            return str(problem), round(time.monotonic() - started, 1), None
        seconds = round(time.monotonic() - started, 1)
        written = Path(out) / "report.json"
        if written.exists():
            return written.read_text(encoding="utf-8"), seconds, done.returncode
        return done.stdout or done.stderr, seconds, done.returncode


def parsed(text: str) -> object:
    """The JSON in a tool's output, or None. Tools that print one JSON object per line give a list.

    道具の出力の中の JSON。なければ None。1行に1つの JSON を出す道具は、リストにする。
    """
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        lines = []
        for line in text.splitlines():
            try:
                lines.append(json.loads(line))
            except json.JSONDecodeError:
                continue
        return lines or None


def stems(paths) -> set[str]:
    """File names without folder and ending. Example: ["code/eval_input.py"] -> {"eval_input"}.

    フォルダと拡張子を除いた、ファイルの名前。
    """
    return {Path(str(path)).stem for path in paths}


# One reader per tool: from its report to (what it reported: file names or package names, how
# many findings). Only findings count; a file or package a tool merely looked at does not.
# 道具ごとの読み取り: レポートから、（報告したもの: ファイル名かパッケージ名、指摘の数）を取り出す。
# 数えるのは、指摘だけ。道具が見ただけのファイルやパッケージは、数えない。
READERS = {
    "ruff (S rules)": lambda r: (stems(i["filename"] for i in r), len(r)),
    "bandit": lambda r: (stems(i["filename"] for i in r["results"]), len(r["results"])),
    "semgrep": lambda r: (stems(i["path"] for i in r["results"]), len(r["results"])),
    "pip-audit": lambda r: (
        {d["name"].lower() for d in r["dependencies"] if d.get("vulns")},
        sum(len(d.get("vulns", [])) for d in r["dependencies"]),
    ),
    "osv-scanner": lambda r: (
        {
            p["package"]["name"].lower()
            for s in r["results"]
            for p in s["packages"]
            if p.get("vulnerabilities")
        },
        sum(len(p.get("vulnerabilities", [])) for s in r["results"] for p in s["packages"]),
    ),
    "trivy": lambda r: (
        {v["PkgName"].lower() for s in r.get("Results") or [] for v in s.get("Vulnerabilities") or []},
        sum(len(s.get("Vulnerabilities") or []) for s in r.get("Results") or []),
    ),
    "detect-secrets": lambda r: (
        stems(name for name, found in r["results"].items() if found),
        sum(len(found) for found in r["results"].values()),
    ),
    "gitleaks": lambda r: (stems(i["File"] for i in r), len(r)),
    "gitleaks + own rule": lambda r: (stems(i["File"] for i in r), len(r)),
    "trufflehog": lambda r: (
        stems(i["SourceMetadata"]["Data"]["Filesystem"]["file"] for i in r if "SourceMetadata" in i),
        sum(1 for i in r if "SourceMetadata" in i),
    ),
}


def read(tool: str, text: str) -> tuple[set[str], int] | None:
    """What a tool reported, from its output; None when the output is not the expected report.

    道具が報告したものを、その出力から読む。出力が想定のレポートでなければ None。
    """
    report = parsed(text)
    if tool == "trufflehog" and report is None:
        report = []
    if tool == "trufflehog" and isinstance(report, dict):
        report = [report]
    try:
        return READERS[tool](report)
    except (KeyError, TypeError, AttributeError):
        return None


def docker(image: str, *args: str, writes_report: bool = False) -> list[str]:
    """A command that runs a tool from its container image on the current folder, mounted read-only.

    With `writes_report`, a second folder is mounted at /out for a tool that writes its report to
    a file; "{out}" is replaced by a fresh folder for each run.

    道具を、コンテナのイメージから動かすコマンド。いまのフォルダを、読み取り専用で見せる。
    `writes_report` を付けると、レポートをファイルに書く道具のために、2つ目のフォルダを /out に見せる。
    "{out}" は、実行のたびに、新しいフォルダに置き換える。
    """
    extra = ["--user", "0", "-v", "{out}:/out"] if writes_report else []
    return ["docker", "run", "--rm", *extra, "-v", ".:/work:ro", "-w", "/work", image, *args]


GITLEAKS = ("--report-format", "json", "--report-path", "/out/report.json", "--exit-code", "0", "--no-banner")
JSON_OUT = ("--output-format", "json")
AUDIT = ("--disable-pip", "--no-deps", "-f", "json", "--progress-spinner", "off")
OSV, TRIVY = "ghcr.io/google/osv-scanner:latest", "aquasec/trivy:latest"
LEAKS, HOG = "ghcr.io/gitleaks/gitleaks:latest", "trufflesecurity/trufflehog:latest"
# kind -> tool -> (needs a container, command for the planted cases, command for the repository).
# The first command runs in the planted folder. The second runs in the repository; for secrets it
# runs in a copy of the committed files only, so that a local `.env` is never read. "{deps}" is
# the repository's dependencies as a requirements file.
# 種類 → 道具 →（コンテナが要るか、仕込んだ例に対するコマンド、リポジトリに対するコマンド）。
# 1つ目は、仕込んだ例のフォルダで動かす。2つ目は、リポジトリで動かす。シークレットの検査は、コミットされた
# ファイルだけの写しの中で動かす（手元の `.env` を決して読まないため）。
CANDIDATES = {
    "static": {
        "ruff (S rules)": (
            False,
            ["uvx", "ruff", "check", "--isolated", "--select", "S", *JSON_OUT, "code"],
            ["uvx", "ruff", "check", "--select", "S", *JSON_OUT, "src"],
        ),
        "bandit": (
            False,
            ["uvx", "bandit", "-q", "-r", "code", "-f", "json"],
            ["uvx", "bandit", "-q", "-r", "src", "-f", "json"],
        ),
        "semgrep": (
            False,
            [
                "uvx",
                "--python",
                "3.12",
                "semgrep",
                "scan",
                "--quiet",
                "--config",
                "p/python",
                "--json",
                "code",
            ],
            [
                "uvx",
                "--python",
                "3.12",
                "semgrep",
                "scan",
                "--quiet",
                "--config",
                "p/python",
                "--json",
                "src",
            ],
        ),
    },
    "dependencies": {
        "pip-audit": (
            False,
            ["uvx", "pip-audit", "-r", "deps/requirements.txt", *AUDIT],
            ["uvx", "pip-audit", "-r", "{deps}", *AUDIT],
        ),
        "osv-scanner": (
            True,
            docker(OSV, "scan", "--format", "json", "--lockfile", "deps/requirements.txt"),
            docker(OSV, "scan", "--format", "json", "--lockfile", "uv.lock"),
        ),
        "trivy": (
            True,
            docker(TRIVY, "fs", "--quiet", "--scanners", "vuln", "--format", "json", "deps"),
            docker(TRIVY, "fs", "--quiet", "--scanners", "vuln", "--format", "json", "uv.lock"),
        ),
    },
    "secrets": {
        "detect-secrets": (
            False,
            ["uvx", "detect-secrets", "scan", "--all-files", "secrets"],
            ["uvx", "detect-secrets", "scan", "--all-files", "."],
        ),
        "gitleaks": (
            True,
            docker(LEAKS, "dir", "secrets", *GITLEAKS, writes_report=True),
            docker(LEAKS, "dir", ".", *GITLEAKS, writes_report=True),
        ),
        # The default rules plus the one rule of our own in .gitleaks.toml (copied next to the cases).
        # 標準のルールに、.gitleaks.toml の自前のルール1つを足したもの（例の隣に写して使う）。
        "gitleaks + own rule": (
            True,
            docker(LEAKS, "dir", "secrets", "--config", ".gitleaks.toml", *GITLEAKS, writes_report=True),
            docker(LEAKS, "dir", ".", "--config", ".gitleaks.toml", *GITLEAKS, writes_report=True),
        ),
        "trufflehog": (
            True,
            docker(HOG, "filesystem", "secrets", "--json", "--no-update", "--no-verification"),
            docker(HOG, "filesystem", ".", "--json", "--no-update", "--no-verification"),
        ),
    },
}
PLANTED = {
    "static": {name for name, _ in INSECURE_CODE},
    "dependencies": {package.split("==")[0] for package in OLD_PACKAGES},
    "secrets": {name for name, _ in made_up_secrets()},
}


def main() -> int:
    """Run the candidates, print each result and write the report.

    候補を動かし、結果を1つずつ表示して、レポートを書く。
    """
    parser = argparse.ArgumentParser(description="Compare candidate scanners for the security gate.")
    parser.add_argument(
        "--containers", action="store_true", help="also run the tools shipped as container images"
    )
    parser.add_argument("--report-out", type=Path, default=REPO / "docs/evidence/scanner-comparison.json")
    args = parser.parse_args()

    report: dict = {"planted": {kind: sorted(names) for kind, names in PLANTED.items()}, "tools": {}}
    with tempfile.TemporaryDirectory() as scratch:
        planted = Path(scratch) / "planted"
        plant(planted)
        shutil.copy(REPO / ".gitleaks.toml", planted / ".gitleaks.toml")
        deps = Path(scratch) / "repository-requirements.txt"
        exported = subprocess.run(  # noqa: S603
            ["uv", "export", "--frozen", "--no-hashes", "--no-emit-project", "--format", "requirements-txt"],  # noqa: S607
            cwd=REPO, capture_output=True, text=True, timeout=TIMEOUT, check=True,
        )  # fmt: skip
        deps.write_text(exported.stdout, encoding="utf-8")
        # The committed files only, for the secret scanners (see CANDIDATES).
        # コミットされたファイルだけ。シークレットの検査のため（CANDIDATES を参照）。
        committed = Path(scratch) / "committed"
        committed.mkdir()
        archive = Path(scratch) / "committed.tar"
        subprocess.run(  # noqa: S603
            ["git", "archive", "--format", "tar", "--output", str(archive), "HEAD"],  # noqa: S607
            cwd=REPO, check=True, timeout=TIMEOUT,
        )  # fmt: skip
        shutil.unpack_archive(archive, committed, filter="data")
        for kind, tools in CANDIDATES.items():
            for name, (container, on_planted, on_repository) in tools.items():
                if (container and not args.containers) or shutil.which(on_planted[0]) is None:
                    report["tools"][name] = {"kind": kind, "ran": False}
                    continue
                first, planted_seconds, planted_status = run(on_planted, planted)
                on_cases = read(name, first)
                command = [part.replace("{deps}", str(deps)) for part in on_repository]
                where = committed if kind == "secrets" else REPO
                second, repository_seconds, repository_status = run(command, where)
                on_code = read(name, second)
                hits = (on_cases[0] if on_cases else set()) & PLANTED[kind]
                # The output of a secret scanner is never copied into the report.
                # シークレットの検査の出力は、レポートに決して写さない。
                note = ""
                if on_cases is None or on_code is None:
                    tail = (first if on_cases is None else second)[-300:]
                    note = "no report was produced" if kind == "secrets" else tail
                report["tools"][name] = {
                    "kind": kind,
                    "ran": on_cases is not None and on_code is not None,
                    "planted_found": len(hits),
                    "planted_total": len(PLANTED[kind]),
                    "planted_missed": sorted(PLANTED[kind] - hits),
                    "planted_seconds": planted_seconds,
                    "repository_findings": on_code[1] if on_code else None,
                    "repository_seconds": repository_seconds,
                    "note": note,
                }
                print(name, json.dumps(report["tools"][name]), flush=True)
    args.report_out.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print(f"\nreport: {args.report_out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
