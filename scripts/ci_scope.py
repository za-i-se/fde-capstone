"""Decide what the pipeline has to run for this push: every gate, or only the checks of documents.

A run of all three gates costs about 26 minutes of the hosted runners. A push that changes nothing but
decision records or plans cannot change what the tests say, so it gets the two checks that do read
documents (the secret scan and the requirements matrix) and nothing else.

Two rules keep this from letting untested code through:

1. The documents are named one by one (DOCUMENT_FOLDERS, DOCUMENT_FILES). Everything that is not on the
   list is code: the policy manuscripts are Markdown and are test input, and docs/evidence is read by
   the quality gate and by the application.
2. The change is measured from the last commit that became a release, not from the commit before. A
   commit whose run was cancelled or failed has no release, so the next push still contains it and
   runs every gate.

Whenever the answer cannot be found (not a push, no earlier release, a command failed), it is "code".

Used by .github/workflows/ci.yml. Decision record: docs/adr/0027.

この push で、パイプラインが何を動かすべきかを決める: すべてのゲートか、文書の検査だけか。

3つのゲートを全部動かすと、ホストされたランナーを約 26 分使う。決定の記録や計画だけを変える push は、
テストの結果を変えられない。だから、文書を実際に読む2つの検査（シークレットのスキャンと要件の対応表）
だけを動かす。

テストされていないコードを通さないための決まりが2つある:

1. 文書は1つずつ名前で挙げる（DOCUMENT_FOLDERS、DOCUMENT_FILES）。一覧にないものは、すべてコードとして扱う:
   方針の原稿は Markdown だがテストの入力で、docs/evidence は品質ゲートとアプリケーションが読む。
2. 変更は、直前の commit からではなく、リリースになった最後の commit から測る。実行が取り消された commit や
   失敗した commit にはリリースがないので、次の push にも含まれ、すべてのゲートが動く。

答えが出せないとき（push ではない、前のリリースがない、コマンドが失敗した）は、いつも "code" にする。

.github/workflows/ci.yml が使う。決定の記録: docs/adr/0027。
"""

from __future__ import annotations

import os
import re
import subprocess
import sys

CODE = "code"
DOCUMENTS = "documents"

# What may change without the gates running. A new folder of documents is added here by hand; until
# then a change in it runs everything, which is the safe side.
# ゲートを動かさずに変えてよいもの。文書の新しいフォルダは、ここに手で足す。足すまでは、その中の変更は
# すべてを動かす（安全な側）。
DOCUMENT_FOLDERS = ("docs/adr/", "docs/images/", "docs/plan/", "docs/postmortems/", "docs/vuln/")
DOCUMENT_FILES = frozenset(
    {
        "README.md",
        "docs/requirements.md",
        "docs/requirements.ja.md",
        "docs/architecture.md",
        "docs/production-design.md",
        "docs/load-test.md",
        "docs/scope.md",
        "docs/exceptions.md",
        "docs/risks.md",
        "docs/release-notes.md",
        "docs/business-case.md",
        "docs/evidence-pack.md",
    }
)

JAPANESE = ".ja.md"

# How far back the last release is looked for, and how long a command may take.
# 最後のリリースをどこまでさかのぼって探すか、コマンドに何秒まで許すか。
ANCESTORS = 200
SECONDS = 60

# The release job uploads its manifest under this name; the commit is the full hash.
# リリースのジョブは、一覧をこの名前でアップロードする。commit は完全なハッシュ。
_RELEASE = re.compile(r"^release-([0-9a-f]{40})$")


def is_document(path: str) -> bool:
    """Whether a changed path is one of the listed documents.

    変更されたパスが、一覧にある文書かどうか。
    """
    if path.endswith(JAPANESE):
        # The Japanese version of a document lies beside it and is a document when the original is.
        # 文書の日本語版は、もとの文書の隣に置く。もとが文書なら、日本語版も文書として扱う。
        path = path[: -len(JAPANESE)] + ".md"
    return path in DOCUMENT_FILES or path.startswith(DOCUMENT_FOLDERS)


def scope_of(paths: list[str]) -> str:
    """ "documents" when something changed and all of it is listed documents; otherwise "code".

    An empty change is "code": it is what a run started again by hand looks like, and such a run is
    asked for in order to see the gates.

    何かが変わっていて、そのすべてが一覧の文書なら "documents"。それ以外は "code"。

    変更が空のときは "code": 手でやり直した実行がそう見える。やり直すのは、ゲートを見たいからである。
    """
    if paths and all(is_document(path) for path in paths):
        return DOCUMENTS
    return CODE


def last_release(ancestors: list[str], released: set[str]) -> str | None:
    """The nearest earlier commit that became a release, or None.

    `ancestors` are the commits before this one, nearest first.

    リリースになった、いちばん近い前の commit。なければ None。

    `ancestors` は、この commit より前の commit を、近い順に並べたもの。
    """
    for commit in ancestors:
        if commit in released:
            return commit
    return None


def _lines(command: list[str]) -> list[str]:
    """Run a command with fixed arguments and return its output lines; a failure raises.

    引数の決まったコマンドを実行し、出力の行を返す。失敗すれば例外になる。
    """
    done = subprocess.run(command, capture_output=True, text=True, timeout=SECONDS, check=True)  # noqa: S603
    return [line for line in done.stdout.splitlines() if line.strip()]


def ancestors_of_head() -> list[str]:
    """The commits before the one that is checked out, nearest first (this commit itself is left out).

    Leaving this commit out matters for a run that is started again: its own release must not make
    the change look empty.

    チェックアウトしている commit より前の commit を、近い順に返す（この commit 自身は含めない）。

    自身を外すのは、やり直した実行のため: 自分のリリースのせいで、変更が空に見えてはいけない。
    """
    return _lines(["git", "rev-list", f"--max-count={ANCESTORS}", "--skip=1", "HEAD"])


def released_commits(repository: str) -> set[str]:
    """The commits that have a release artifact that has not expired (the newest hundred artifacts).

    Read through the `gh` command, which takes its token from the environment (GH_TOKEN).

    期限の切れていないリリースの成果物がある commit（新しいほうから 100 個の成果物）。

    `gh` コマンドで読む。トークンは環境変数（GH_TOKEN）から取られる。
    """
    names = _lines(
        [
            "gh",
            "api",
            f"repos/{repository}/actions/artifacts?per_page=100",
            "--jq",
            ".artifacts[] | select(.expired | not) | .name",
        ]
    )
    return {found.group(1) for name in names if (found := _RELEASE.match(name))}


def changed_since(base: str) -> list[str]:
    """Every path that differs between `base` and the commit that is checked out.

    Renames are listed as a removal and an addition, so a file moved out of the code into a folder
    of documents still shows its old place.

    `base` と、チェックアウトしている commit のあいだで違うパスをすべて返す。

    名前の変更は「削除」と「追加」として並べる。コードから文書のフォルダへ移したファイルも、元の場所が
    見えるようにするため。
    """
    return _lines(["git", "diff", "--name-only", "--no-renames", base, "HEAD"])


def decide(event: str, repository: str) -> tuple[str, str]:
    """The scope of this run and one sentence that says why.

    この実行の範囲と、その理由の1文。
    """
    if event != "push":
        return CODE, f"the event is {event or 'unknown'}, not a push"
    try:
        base = last_release(ancestors_of_head(), released_commits(repository))
        if base is None:
            return CODE, "no earlier release was found to compare with"
        paths = changed_since(base)
    except (OSError, subprocess.SubprocessError) as error:
        return CODE, f"the comparison could not be made ({type(error).__name__})"
    scope = scope_of(paths)
    if scope == DOCUMENTS:
        return scope, f"{len(paths)} changed since release {base[:7]}, all of them listed documents"
    other = next((path for path in paths if not is_document(path)), None)
    if other is None:
        return scope, f"nothing changed since release {base[:7]}"
    return scope, f"{len(paths)} changed since release {base[:7]}, among them {other}"


def main() -> int:
    """Print the decision and hand it to the workflow (GITHUB_OUTPUT, GITHUB_STEP_SUMMARY).

    決定を表示し、ワークフローに渡す（GITHUB_OUTPUT、GITHUB_STEP_SUMMARY）。
    """
    scope, reason = decide(os.environ.get("GITHUB_EVENT_NAME", ""), os.environ.get("GITHUB_REPOSITORY", ""))
    print(f"scope={scope}: {reason}")
    if output := os.environ.get("GITHUB_OUTPUT"):
        with open(output, "a", encoding="utf-8") as file:
            file.write(f"scope={scope}\n")
    if summary := os.environ.get("GITHUB_STEP_SUMMARY"):
        with open(summary, "a", encoding="utf-8") as file:
            file.write(f"**Scope: {scope}** ({reason})\n")
    return 0


if __name__ == "__main__":
    sys.exit(main())
