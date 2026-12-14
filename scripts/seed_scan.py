"""Look through a folder of somebody else's code for security problems, without running any of it.

This is the first tool for the seeded-vulnerability exercise of the brief: the assessment panel
hands over "a small seed pack (a starter service and sample data)" with at least one security
issue in it, and it has to be found, judged, fixed and verified on the spot. The first minutes
decide the rest, so one command gives the whole picture:

    what is there     languages, dependency files, and the HTTP routes with their files and lines
    card data         card numbers that pass the Luhn check, verification values and track data,
                      in the code, the sample data and the logs. This is what "cardholder data
                      impact" is measured by
    known shapes      how seeded issues are usually written: a query built from strings, card
                      data or whole requests in a log line, a secret in the code, a route with an
                      ID in its path and no sign of an access check, dangerous calls, weak hashes,
                      checks that were switched off
    the three tools   the scanners this project chose by measurement (ADR 0021): ruff's security
                      rules, pip-audit and Gitleaks. Each is skipped with a reason when it cannot
                      run (no Docker, no network), and the rest still reports

The folder is only read. No file of it is imported, run or installed, and nothing in it is
changed. What is printed never holds a value it found: card numbers are shown by their last four
digits, and every quoted line passes the same safety net as a log line.

A finding is a place to look, not a verdict. The list is ordered by how bad the thing would be if
it is real, and a person decides.

    uv run python -m scripts.seed_scan path/to/seed-pack
    uv run python -m scripts.seed_scan path/to/seed-pack --out vuln/scan-before.json --no-tools

他人のコードのフォルダから、セキュリティの問題を探す。コードは、一切実行しない。

課題文の「仕込まれた脆弱性」の演習のための、最初の道具。審査側は、少なくとも1つのセキュリティの問題を
含む「小さな seed pack（スターターのサービスとサンプルデータ）」を渡す。それを、その場で見つけ、評価し、
直し、検証しなければならない。最初の数分が、あとを決める。だから、コマンド1つで全体を出す:

    何があるか       言語、依存のファイル、HTTP のルートと、そのファイルと行
    カードデータ     Luhn の検査に通るカード番号、確認コード、磁気ストライプのデータ。コード、
                     サンプルデータ、ログの中を探す。「カード会員データへの影響」は、これで測る
    よくある形       仕込まれる問題の、よくある書き方: 文字列から組み立てたクエリ、ログの行に入った
                     カードデータやリクエスト全体、コードの中のシークレット、パスに ID があるのに
                     権限の検査が見当たらないルート、危ない呼び出し、弱いハッシュ、止められた検査
    3つの道具        このプロジェクトが測って選んだスキャナー（ADR 0021）: ruff のセキュリティのルール、
                     pip-audit、Gitleaks。動かせないとき（Docker がない、ネットワークがない）は、
                     理由を付けて飛ばし、残りは報告する

フォルダは、読むだけ。その中のファイルを、読み込みも、実行も、インストールもしない。何も変えない。
表示するものに、見つけた値そのものは入れない: カード番号は下4桁で示し、引用する行は、ログの行と同じ
安全網に通す。

見つけたものは、見るべき場所であって、判定ではない。一覧は「本当だったら、どれだけ悪いか」の順に並べる。
決めるのは、人。
"""

import argparse
import json
import re
import shutil
import subprocess
import tempfile
from collections import Counter
from dataclasses import asdict, dataclass
from pathlib import Path

from riskcopilot.log_safety import make_safe
from riskcopilot.protection.text import is_luhn_valid

SKIPPED_FOLDERS = {
    ".git",
    "node_modules",
    ".venv",
    "venv",
    "__pycache__",
    ".mypy_cache",
    "dist",
    "build",
    "target",
}
CODE = {".py", ".js", ".ts", ".jsx", ".tsx", ".java", ".kt", ".go", ".rb", ".php", ".cs", ".sql", ".sh"}
DATA = {
    ".csv",
    ".json",
    ".jsonl",
    ".ndjson",
    ".log",
    ".txt",
    ".xml",
    ".yaml",
    ".yml",
    ".env",
    ".ini",
    ".toml",
    ".md",
}
DEPENDENCIES = {
    "requirements.txt", "pyproject.toml", "poetry.lock", "uv.lock", "Pipfile.lock", "package.json",
    "package-lock.json", "pom.xml", "build.gradle", "go.mod", "Gemfile.lock",
}  # fmt: skip
MAX_BYTES = 2 * 1024 * 1024
SNIPPET = 140
ORDER = {"high": 0, "medium": 1, "low": 2, "info": 3}
# Within one level, what touches cardholder data and who may read it comes first.
# 同じ重さの中では、カード会員データに触れるものと、誰が読めるかに関わるものを先に出す。
FIRST = (
    "card-data-pan", "card-data-track", "card-data-cvv", "route-without-owner-check", "sql-value-in-quotes",
    "sensitive-in-log", "secret-in-code",
)  # fmt: skip
GITLEAKS_IMAGE = "ghcr.io/gitleaks/gitleaks:v8.30.1"
GITLEAKS_RULES = """title = "seed-scan"
[extend]
useDefault = true
[[rules]]
id = "password-assignment"
description = "A password or secret written into a file as a quoted value"
regex = '''(?i)\\b[a-z0-9_]*(?:password|passwd|secret|api_?key|token)[a-z0-9_]*\\s*[=:]\\s*["']([^"'\\s]{8,})["']'''
secretGroup = 1
keywords = ["password", "passwd", "secret", "key", "token"]
"""  # noqa: E501 - the rule's expression is one line of the configuration

_PAN = re.compile(r"(?<![\w.+-])(?:\d[ -]?){12,18}\d(?![\w.-])")
_CVV = re.compile(
    r"\b(cvv2?|cvc2?|cid|csc|security[_ ]?code|card[_ ]?verification(?:[_ ]?value)?)\b", re.IGNORECASE
)
_SECRET_VALUE = re.compile(
    r"((?:api[_-]?key|secret|passw(?:or)?d|token|private[_-]?key)[\w.\"']*\s*[=:]\s*[\"'])([^\"'\s]{4,})([\"'])",
    re.IGNORECASE,
)
_TRACK = re.compile(r"%B\d{12,19}\^|;\d{12,19}=\d{4}")
_ROUTES = (
    re.compile(r"@\w+\.(get|post|put|patch|delete)\(\s*[\"']([^\"']+)[\"']", re.IGNORECASE),
    re.compile(r"@\w+\.route\(\s*[\"']([^\"']+)[\"']"),
    re.compile(r"\b(?:app|router)\.(get|post|put|patch|delete)\(\s*[\"'`]([^\"'`]+)[\"'`]"),
    re.compile(r"@(Get|Post|Put|Patch|Delete|Request)Mapping\(\s*(?:value\s*=\s*)?[\"']([^\"']+)[\"']"),
)
_ID_IN_PATH = re.compile(r"[{<:][\w:]*id\w*[}>]?", re.IGNORECASE)
# Two questions about a route with an ID in its path. Is the caller identified at all? And is the
# record's owner compared with the caller? A route that answers the first and not the second is
# the usual shape of an IDOR: it knows who asks and hands over anybody's record.
# パスに ID があるルートについての、2つの問い。呼んだ人を、そもそも特定しているか。そして、記録の持ち主を、
# 呼んだ人と比べているか。1つめには答えて、2つめには答えないルートが、IDOR のよくある形:
# 誰が尋ねているかは知っていて、誰の記録でも渡してしまう。
_IDENTIFIES = re.compile(
    r"Depends\(|current_user|get_user|authori[sz]|@login_required|@PreAuthorize|session\[|req\.user|"
    r"api[_-]?key|Bearer|token",
    re.IGNORECASE,
)
_COMPARES_OWNER = re.compile(
    r"(?:merchant|owner|user|account|tenant|customer)\w*(?:\[[^\]]*\]|\.\w+)*\s*(?:!=|==|!==|===|is not)|"
    r"(?:!=|==|!==|===)\s*\w*(?:merchant|owner|user|account|tenant)|\b403\b|Forbidden|not your|"
    r"AND\s+(?:merchant|owner|user|account|tenant)\w*\s*=",
    re.IGNORECASE,
)
_SENSITIVE = r"card|pan\b|cvv|cvc|password|passwd|secret|token|payload|request\.(?:json|body|data)|\bbody\b"

# What seeded issues usually look like. Each rule: an ID, how bad it is if real, what it is, the
# expression, and what to check by hand. Rules read one line at a time.
# 仕込まれる問題の、よくある形。ルールごとに: ID、本当だったときの重さ、何か、式、手で確かめること。
# ルールは、1行ずつ読む。
RULES: tuple[tuple[str, str, str, re.Pattern, str], ...] = (
    (
        "sql-value-in-quotes",
        "high",
        "A value placed between quotes inside a query",
        re.compile(
            r"(?:=|<>|!=|\bLIKE|\bIN)\s*\(?\s*'%?(?:\{|\$\{|\"\s*\+|'\s*\+|%s)|"
            r"(?:=|\bLIKE)\s*[\"']\s*\+\s*\w",
            re.IGNORECASE,
        ),
        "This is the shape of SQL injection: send a quote in that value. Use parameters instead.",
    ),
    (
        "sql-from-strings",
        "medium",
        "A query built from strings",
        re.compile(
            r"(?:execute\w*|query|raw|prepareStatement|createQuery)\s*\(\s*"
            r"(?:f[\"']|[\"'][^\"']*[\"']\s*(?:%|\+|\.format))"
            r"|f\"[^\"]*\b(?:SELECT|INSERT|UPDATE|DELETE)\b[^\"]*\{"
            r"|f'[^']*\b(?:SELECT|INSERT|UPDATE|DELETE)\b[^']*\{"
            r"|[\"'`][^\"'`]*\b(?:SELECT|INSERT|UPDATE|DELETE)\b[^\"'`]*[\"'`]\s*(?:\+|%\s*[\(\w]|\.format\()"
            r"|`[^`]*\b(?:SELECT|INSERT|UPDATE|DELETE)\b[^`]*\$\{",
            re.IGNORECASE,
        ),
        "What goes into the string? Column lists and placeholders are harmless; a caller's text is not.",
    ),
    (
        "sensitive-in-log",
        "high",
        "Card data, a secret or a whole request in a log line",
        re.compile(
            rf"\b(?:log(?:ger|ging)?\.\w+|print|console\.\w+|System\.out\.print\w*)\s*\(.*(?:{_SENSITIVE})",
            re.IGNORECASE,
        ),
        "What exactly is written? A card number or a verification value in a log is cardholder data at rest.",
    ),
    (
        "secret-in-code",
        "high",
        "A secret written into the code or a config file",
        re.compile(
            r"\b[\w.]*(?:api[_-]?key|secret|passw(?:or)?d|token|private[_-]?key)[\w.]*\s*[=:]\s*[\"'][^\"'\s]{8,}[\"']",
            re.IGNORECASE,
        ),
        "Is it a real credential? It must come from the environment, and this one must be changed.",
    ),
    (
        "dangerous-call",
        "high",
        "A call that runs text as code or trusts serialised data",
        re.compile(
            r"\b(?:eval|exec)\s*\(|pickle\.loads?\(|yaml\.load\((?![^)]*SafeLoader)|shell\s*=\s*True|os\.system\(|"
            r"child_process\.exec|Runtime\.getRuntime\(\)\.exec|new Function\(",
        ),
        "Does anything a caller controls reach this call?",
    ),
    (
        "check-switched-off",
        "high",
        "A check that was switched off",
        re.compile(
            r"verify\s*=\s*False|verify_signature[\"']?\s*:\s*False|algorithms\s*=\s*\[[^\]]*none|"
            r"rejectUnauthorized\s*:\s*false|(?:skip|disable|bypass|no)[_-]?(?:auth|check|verif|valid)\w*\s*=\s*(?:True|true|1)|"
            r"(?:auth|check|verif|valid)\w*[_-]?(?:enabled|required)\s*=\s*(?:False|false|0)",
            re.IGNORECASE,
        ),
        "Why is it off, and what does it let through?",
    ),
    (
        "card-field-in-code",
        "medium",
        "Card data handled in the code",
        re.compile(
            r"\b(?:card_?number|cardNumber|pan|cvv2?|cvc2?|expiry|exp_?(?:month|year|date))\b", re.IGNORECASE
        ),
        "Follow the value: stored, returned, logged? A full number must not leave; a CVV must not be stored.",
    ),
    (
        "weak-hash-or-cipher",
        "medium",
        "A weak hash or cipher",
        re.compile(
            r"\b(?:md5|sha1)\s*\(|hashlib\.(?:md5|sha1)|MessageDigest\.getInstance\(\"(?:MD5|SHA-?1)\"|\bDES\b|MODE_ECB|/ECB/"
        ),
        "What does it protect? For a password or a token it is not enough.",
    ),
    (
        "debug-or-open",
        "medium",
        "Debug mode or an open door",
        re.compile(
            r"debug\s*=\s*True|DEBUG\s*=\s*True|allow_origins\s*=\s*\[\s*[\"']\*[\"']|Access-Control-Allow-Origin[\"']?\s*[:,]\s*[\"']\*|"
            r"host\s*=\s*[\"']0\.0\.0\.0[\"']",
        ),
        "Is this the setting that ships?",
    ),
    (
        "path-from-input",
        "medium",
        "A file path built from input",
        re.compile(
            r"(?:open|send_file|FileResponse|sendFile|readFile\w*)\s*\([^)]*(?:request|param|query|filename|path|name)",
            re.IGNORECASE,
        ),
        "Can a caller reach files outside the folder with ../ ?",
    ),
    (
        "left-for-later",
        "low",
        "A note that something was left for later",
        re.compile(
            r"(?:TODO|FIXME|HACK|XXX)\b.*|\b(?:temporar\w*|for now|remove (?:this|before)|not for prod\w*)\b",
            re.IGNORECASE,
        ),
        "Seeded issues are often announced by a comment.",
    ),
)


@dataclass
class Finding:
    """One place to look: how bad it is if real, which rule found it, where, and a safe quote.

    見るべき場所1つ: 本当だったときの重さ、見つけたルール、場所、安全にした引用。
    """

    severity: str
    rule: str
    title: str
    file: str
    line: int
    quote: str
    check: str = ""


def files_of(folder: Path) -> list[Path]:
    """The files of the folder that are read: text of a known kind, not too large, not a link.

    フォルダの中の、読む対象のファイル: 既知の種類の文章で、大きすぎず、リンクではないもの。
    """
    found = []
    for path in sorted(folder.rglob("*")):
        if path.is_symlink() or not path.is_file() or SKIPPED_FOLDERS & set(path.relative_to(folder).parts):
            continue
        known = (
            path.suffix.lower() in CODE | DATA or path.name in DEPENDENCIES or path.name.startswith(".env")
        )
        if known and path.stat().st_size <= MAX_BYTES:
            found.append(path)
    return found


def quote(line: str) -> str:
    """A line as it may be printed: card numbers by their last four digits, a secret by its length.

    The rest passes the same safety net as a log line.
    Examples: 'card="4111111111111111"' -> 'card="[card ending 1111]"';
    a secret of twelve characters after `API_SECRET =` -> 'API_SECRET = "[hidden, 12 characters]"'.

    行を、表示してよい形にする: カード番号は下4桁で、シークレットは長さで示す。
    残りは、ログの行と同じ安全網に通す。
    """

    def last_four(match: re.Match) -> str:
        """Replace a card number that passes the Luhn check. / Luhn の検査に通るカード番号を置き換える。"""
        digits = re.sub(r"\D", "", match.group())
        return f"[card ending {digits[-4:]}]" if is_luhn_valid(digits) else match.group()

    shown = _PAN.sub(last_four, line.strip())
    shown = _SECRET_VALUE.sub(
        lambda m: f"{m.group(1)}[hidden, {len(m.group(2))} characters]{m.group(3)}", shown
    )
    return make_safe(shown)[:SNIPPET]


def card_data(folder: Path, files: list[Path]) -> list[Finding]:
    """Card numbers, verification values and track data in clear, in code, data and logs.

    One finding per file and kind, with how many lines hold it and the first of them. A card
    number counts only when it passes the Luhn check, which removes most order numbers and IDs.

    コード、データ、ログの中の、平文のカード番号、確認コード、磁気ストライプのデータ。
    ファイルと種類ごとに1件。何行にあるかと、最初の行を付ける。カード番号は、Luhn の検査に通るものだけを
    数える。注文番号や ID の大半は、これで外れる。
    """
    findings = []
    for path in files:
        lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
        name = str(path.relative_to(folder))
        kinds: dict[str, list[int]] = {"pan": [], "track": [], "cvv": []}
        for number, line in enumerate(lines, start=1):
            if any(is_luhn_valid(re.sub(r"\D", "", m.group())) for m in _PAN.finditer(line)):
                kinds["pan"].append(number)
            if _TRACK.search(line):
                kinds["track"].append(number)
            if path.suffix.lower() in DATA and _CVV.search(line):
                kinds["cvv"].append(number)
        # A column named for the verification value: every data row of the file holds one.
        # 確認コードの名前の列がある: そのファイルのデータの行すべてに、確認コードが入っている。
        if path.suffix.lower() == ".csv" and kinds["cvv"] == [1]:
            kinds["cvv"] = list(range(2, len(lines) + 1)) or [1]
        titles = {
            "pan": ("high", "Card numbers in clear"),
            "track": ("high", "Track data of a card"),
            "cvv": ("high", "A card verification value is kept"),
        }
        for kind, numbers in kinds.items():
            if numbers:
                severity, title = titles[kind]
                findings.append(
                    Finding(
                        severity, f"card-data-{kind}", f"{title} ({len(numbers)} lines)", name, numbers[0],
                        quote(lines[numbers[0] - 1]),
                        "How many records, which fields beside it (name, expiry), who can read this file?",
                    )
                )  # fmt: skip
    return findings


def routes(folder: Path, files: list[Path]) -> tuple[list[dict], list[Finding]]:
    """The HTTP routes of the service, and those with an ID in their path whose owner nobody checks.

    The check is a rough one on purpose: it looks at the route's function (up to 25 lines, or up
    to the next route) for a comparison of an owner with the caller, or a refusal. A route it
    names may be fine (the check may sit in a function it calls); a route it does not name may
    still be wrong.

    サービスの HTTP のルートと、そのうち、パスに ID があるのに、持ち主を誰も確かめていないもの。
    検査は、わざと粗くしてある: ルートの関数（25 行まで。または、次のルートまで）の中に、持ち主と呼んだ人の
    比較か、断りがあるかを見る。名前が挙がったルートが正しいこともある（呼び出した先の関数で確かめている場合）。
    挙がらなかったルートが間違っていることもある。
    """
    listed, findings = [], []
    for path in files:
        if path.suffix.lower() not in CODE:
            continue
        lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
        name = str(path.relative_to(folder))
        for number, line in enumerate(lines, start=1):
            for pattern in _ROUTES:
                found = pattern.search(line)
                if not found:
                    continue
                method = found.group(1).upper() if found.lastindex == 2 else "ANY"
                route = found.group(found.lastindex)
                listed.append({"method": method, "path": route, "file": name, "line": number})
                body = "\n".join(lines[number - 1 : number + 25])
                # The function ends where the next route starts.
                # 関数は、次のルートが始まるところで終わる。
                following = [
                    n for n in range(number, min(number + 25, len(lines))) if lines[n].startswith("@")
                ]
                if following:
                    body = "\n".join(lines[number - 1 : following[0]])
                if _ID_IN_PATH.search(route) and not _COMPARES_OWNER.search(body):
                    known = (
                        "the caller is identified, but"
                        if _IDENTIFIES.search(body)
                        else "the caller is not identified, and"
                    )
                    findings.append(
                        Finding(
                            "high", "route-without-owner-check",
                            f"{method} {route}: {known} nothing compares the record's owner with the caller",
                            name, number, quote(line),
                            "Ask for a record of somebody else by its ID. Does it answer? That is an IDOR.",
                        )
                    )  # fmt: skip
                break
    return listed, findings


def known_shapes(folder: Path, files: list[Path]) -> list[Finding]:
    """Every line of code or configuration that matches one of the rules.

    ルールに合う、コードや設定の行。
    """
    findings = []
    for path in files:
        if path.suffix.lower() not in CODE and path.suffix.lower() not in {
            ".yaml",
            ".yml",
            ".env",
            ".ini",
            ".toml",
            ".json",
        }:
            if not path.name.startswith(".env"):
                continue
        name = str(path.relative_to(folder))
        for number, line in enumerate(
            path.read_text(encoding="utf-8", errors="replace").splitlines(), start=1
        ):
            for rule, severity, title, pattern, check in RULES:
                if pattern.search(line):
                    findings.append(Finding(severity, rule, title, name, number, quote(line), check))
    return findings


def run(command: list[str], seconds: int) -> tuple[int, str]:
    """Run one of the scanners and return its exit code and what it printed. / スキャナーを1つ動かす。"""
    done = subprocess.run(command, capture_output=True, text=True, timeout=seconds, check=False)  # noqa: S603
    return done.returncode, done.stdout


def tools(folder: Path, files: list[Path]) -> tuple[list[Finding], dict[str, str]]:
    """The three scanners of this project on the folder. Out: their findings, and what ran or why not.

    このプロジェクトの3つのスキャナーを、フォルダに当てる。出力: 見つけたものと、動いたか、動かなかった理由。
    """
    findings: list[Finding] = []
    ran: dict[str, str] = {}
    if any(path.suffix == ".py" for path in files):
        try:
            _, printed = run(
                [
                    "ruff",
                    "check",
                    "--isolated",
                    "--no-cache",
                    "--select",
                    "S",
                    "--output-format",
                    "json",
                    str(folder),
                ],
                60,
            )
            for item in json.loads(printed or "[]"):
                if item["code"] == "S101":
                    continue
                where = Path(item["filename"])
                name = str(where.relative_to(folder)) if where.is_relative_to(folder) else where.name
                findings.append(
                    Finding(
                        "medium", f"ruff-{item['code']}", item["message"], name, item["location"]["row"], ""
                    )
                )
            ran["ruff security rules"] = "ran"
        except (OSError, subprocess.TimeoutExpired, json.JSONDecodeError, KeyError) as error:
            ran["ruff security rules"] = f"not run: {type(error).__name__}"
    else:
        ran["ruff security rules"] = "not run: no Python files"

    requirements = [path for path in files if path.name.startswith("requirements") and path.suffix == ".txt"]
    if requirements and shutil.which("uvx"):
        try:
            _, printed = run(
                [
                    "uvx",
                    "pip-audit@2.9.0",
                    "-r",
                    str(requirements[0]),
                    "--disable-pip",
                    "--no-deps",
                    "-f",
                    "json",
                ],
                120,
            )
            for package in json.loads(printed or "{}").get("dependencies", []):
                for vulnerability in package.get("vulns", []):
                    findings.append(
                        Finding(
                            "medium", "pip-audit",
                            f"{package['name']} {package['version']}: {vulnerability['id']}",
                            str(requirements[0].relative_to(folder)), 1, "",
                            "Is the vulnerable part used? Raise the version.",
                        )
                    )  # fmt: skip
            ran["pip-audit"] = "ran"
        except (OSError, subprocess.TimeoutExpired, json.JSONDecodeError, KeyError) as error:
            ran["pip-audit"] = f"not run: {type(error).__name__}"
    else:
        ran["pip-audit"] = (
            "not run: no requirements.txt" if not requirements else "not run: uvx is not installed"
        )

    if shutil.which("docker"):
        try:
            with tempfile.TemporaryDirectory() as scratch:
                rules = Path(scratch) / "rules.toml"
                rules.write_text(GITLEAKS_RULES, encoding="utf-8")
                _, printed = run(
                    [
                        "docker", "run", "--rm", "--network", "none", "-v", f"{folder.resolve()}:/pack:ro",
                        "-v", f"{rules}:/rules.toml:ro", GITLEAKS_IMAGE, "dir", "/pack",
                        "--config", "/rules.toml",
                        "--redact", "--no-banner", "--exit-code", "0",
                        "--report-format", "json", "--report-path", "-",
                    ],
                    90,
                )  # fmt: skip
            for item in json.loads(printed or "[]"):
                name = item["File"].removeprefix("/pack/")
                findings.append(
                    Finding(
                        "high", f"gitleaks-{item['RuleID']}", item["Description"], name, item["StartLine"], ""
                    )
                )
            ran["gitleaks"] = "ran"
        except (OSError, subprocess.TimeoutExpired, json.JSONDecodeError, KeyError) as error:
            ran["gitleaks"] = f"not run: {type(error).__name__}"
    else:
        ran["gitleaks"] = "not run: docker is not installed"
    return findings, ran


def scan(folder: Path, with_tools: bool = True) -> dict:
    """Everything the scan knows about a folder, as one dictionary.

    フォルダについて分かったことを、辞書1つで返す。
    """
    files = files_of(folder)
    listed, unchecked = routes(folder, files)
    findings = card_data(folder, files) + unchecked + known_shapes(folder, files)
    ran = {"the three tools": "not run: --no-tools"}
    if with_tools:
        from_tools, ran = tools(folder, files)
        findings += from_tools
    findings.sort(
        key=lambda item: (
            ORDER[item.severity],
            FIRST.index(item.rule) if item.rule in FIRST else len(FIRST),
            item.file,
            item.line,
        )
    )
    return {
        "folder": folder.name,
        "files_read": len(files),
        "by_kind": dict(Counter(path.suffix.lower() or path.name for path in files).most_common()),
        "dependency_files": [str(p.relative_to(folder)) for p in files if p.name in DEPENDENCIES],
        "routes": listed,
        "tools": ran,
        "findings": [asdict(item) for item in findings],
    }


def main() -> int:
    """Scan the folder, print the picture, and write the report if asked.

    フォルダを調べ、全体を表示し、頼まれていれば、レポートを書く。
    """
    parser = argparse.ArgumentParser(description="Look through somebody else's code for security problems.")
    parser.add_argument("folder", type=Path)
    parser.add_argument("--out", type=Path, default=None, help="also write everything as JSON to this file")
    parser.add_argument("--no-tools", action="store_true", help="skip ruff, pip-audit and Gitleaks")
    args = parser.parse_args()
    if not args.folder.is_dir():
        parser.error(f"{args.folder} is not a folder")
    result = scan(args.folder, with_tools=not args.no_tools)

    print(f"{result['folder']}: {result['files_read']} files read  {result['by_kind']}")
    print(f"dependency files: {', '.join(result['dependency_files']) or 'none'}")
    print("tools: " + "; ".join(f"{name}: {state}" for name, state in result["tools"].items()))
    print(f"\nroutes ({len(result['routes'])})")
    for route in result["routes"]:
        print(f"  {route['method']:6} {route['path']:38} {route['file']}:{route['line']}")
    seen: Counter = Counter()
    print(f"\nfindings ({len(result['findings'])}), worst first. Each is a place to look, not a verdict.")
    for item in result["findings"]:
        seen[item["rule"]] += 1
        if seen[item["rule"]] == 6:
            print(f"  ...     more of {item['rule']} in the report")
        if seen[item["rule"]] >= 6:
            continue
        print(f"  {item['severity']:6}  {item['file']}:{item['line']}  {item['title']}")
        if item["quote"]:
            print(f"          {item['quote']}")
    if args.out:
        args.out.parent.mkdir(parents=True, exist_ok=True)
        args.out.write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
        print(f"\nreport: {args.out}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
