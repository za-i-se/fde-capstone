"""The manifest of a release: everything that decides how the system behaves, by version and hash.

A release is more than a commit. The same code scores differently with another model file,
alerts differently with another threshold, writes differently with another prompt. The manifest
names each of these parts, so that three questions have an answer:

    what is running?        `components()` reads the parts from the code and files themselves
    is it what was tested?  CI builds the manifest of a commit after every gate has passed;
                            a process started with RELEASE_MANIFEST compares itself with it and
                            does not start when they differ
    what do we go back to?  rolling back is starting the previous manifest's image; every score
                            names the model and the rules that made it, so what a bad release
                            scored is found and computed again (ADR 0029)

リリースの一覧（manifest）: システムの振る舞いを決めるものすべてを、版とハッシュで表す。

リリースは、commit だけでは決まらない。同じコードでも、モデルのファイルが違えばスコアが変わり、しきい値が
違えばアラートが変わり、プロンプトが違えば下書きが変わる。一覧は、こうした部品の1つ1つに名前を付ける。
そうすると、3つの問いに答えられる:

    何が動いているか          `components()` が、コードとファイルそのものから部品を読む
    テストしたものと同じか    CI は、すべてのゲートを通った commit について一覧を作る。
                              RELEASE_MANIFEST を付けて起動したプロセスは、自分を一覧と比べ、
                              違っていれば起動しない
    どこへ戻すか              戻すとは、前の一覧のイメージで起動し直すこと。スコアには、採点した
                              モデルとルールの名前が入っているので、悪いリリースが採点したものを
                              特定し、計算し直せる（ADR 0029）
"""

import hashlib
import json
from datetime import UTC, datetime
from pathlib import Path

import psycopg

from riskcopilot import __version__
from riskcopilot.config import Settings
from riskcopilot.db.migrate import MIGRATIONS
from riskcopilot.scoring import scorer
from riskcopilot.scoring.model import MODEL_FILE
from riskcopilot.scoring.rules import RULES

MANIFEST_VERSION = 1
# The version of the approval limits this code was tested with (migration 0011).
# このコードをテストしたときの、承認の上限の版（migration 0011）。
APPROVAL_LIMITS = "approval-limits-1"


class ReleaseMismatch(RuntimeError):
    """The running code is not what its manifest says. `differences` lists the parts that differ.

    動いているコードが、一覧の言うものと違う。`differences` に、違っている部品が並ぶ。
    """

    def __init__(self, differences: list[str]) -> None:
        """In: the differences, one sentence each. / 入力: 違い。1つにつき1文。"""
        super().__init__("This process does not match its release manifest: " + " ".join(differences))
        self.differences = differences


def _sha256(data: bytes) -> str:
    """The SHA-256 of some bytes, as hex. / バイト列の SHA-256（16 進）。"""
    return hashlib.sha256(data).hexdigest()


def rules_version() -> str:
    """A name for the rules as they are now: it changes when a rule, its numbers or its score changes.

    The description of each rule is built from its numbers (minutes, counts), so a changed
    number changes the name. Example: "rules-3f9a1c2b".

    いまのルールに付ける名前: ルール、その数字、ルールのスコアのどれかが変わると、名前も変わる。
    ルールの説明は、その数字（分、件数）から組み立てているので、数字が変われば名前が変わる。
    """
    text = json.dumps([[rule.code, rule.description] for rule in RULES] + [scorer.RULE_SCORE])
    return f"rules-{_sha256(text.encode())[:8]}"


def components(settings: Settings, model_file: Path = MODEL_FILE, scoring_only: bool = False) -> dict:
    """What this code is made of, read from the code and the files themselves.

    Out: a dict with one entry per part that decides behaviour. Nothing in it is a secret.
    Example: {"fraud_model": {"version": "lr-20261126-40f5eb37", "sha256": "...", "thresholds":
    {"review": 0.15, "high": 0.9}}, "rules": "rules-3f9a1c2b", "prompts": {...}, ...}.

    With `scoring_only`, only the parts the scoring worker runs on (application, model, rules,
    migrations). The worker must not load any language-model code, and the prompts live there.

    このコードが何でできているかを、コードとファイルそのものから読む。
    出力: 振る舞いを決める部品ごとに1項目の辞書。シークレットは入らない。

    `scoring_only` を付けると、採点ワーカーが使う部品だけ（アプリ、モデル、ルール、migration）。
    ワーカーは、言語モデルのコードを読み込んではならない。プロンプトは、そちら側にある。
    """
    raw = model_file.read_bytes()
    model = json.loads(raw)
    parts = {
        "application": __version__,
        "fraud_model": {
            "version": model["version"],
            "sha256": _sha256(raw),
            "thresholds": model["thresholds"],
        },
        "rules": rules_version(),
        "migrations": sorted(path.name for path in MIGRATIONS.glob("*.sql"))[-1],
    }
    if scoring_only:
        return parts
    from riskcopilot.copilot import chat
    from riskcopilot.disputes import drafting
    from riskcopilot.retrieval.chunking import CHUNKER_VERSION

    return parts | {
        "prompts": {
            "representment": {
                "version": drafting.PROMPT_VERSION,
                "sha256": _sha256(drafting.INSTRUCTIONS.encode()),
            },
            "copilot": {"version": chat.PROMPT_VERSION, "sha256": _sha256(chat.INSTRUCTIONS.encode())},
        },
        "approval_limits": APPROVAL_LIMITS,
        "llm_model": settings.llm_model,
        "embedding_model": settings.embedding_model,
        "chunker": CHUNKER_VERSION,
    }


def build(settings: Settings, commit: str, image: str = "", gates: dict | None = None) -> dict:
    """The manifest of a release: the components plus which build it is and which gates it passed.

    In: the settings, the commit, the reference of the image (may be empty before one exists),
    and the gates with the address of the run that passed each.

    リリースの一覧: 部品に、どのビルドか、どのゲートを通ったかを足したもの。
    """
    return {
        "manifest_version": MANIFEST_VERSION,
        "commit": commit,
        "image": image,
        "built_at": datetime.now(UTC).isoformat(timespec="seconds"),
        "gates": gates or {},
        **components(settings),
    }


def _flat(value: object, prefix: str = "") -> dict[str, object]:
    """A nested dict as one level, with dotted names. Example: {"a": {"b": 1}} -> {"a.b": 1}.

    入れ子の辞書を、点でつないだ名前の1段にする。
    """
    if not isinstance(value, dict):
        return {prefix: value}
    flat: dict[str, object] = {}
    for name, inner in value.items():
        flat |= _flat(inner, f"{prefix}.{name}" if prefix else name)
    return flat


def differences(manifest: dict, running: dict) -> list[str]:
    """Where the running code differs from a manifest, one sentence per part; empty when they agree.

    Example: ["fraud_model.thresholds.review: the manifest says 0.15, this code has 0.05."].
    The parts that describe the build (commit, image, time, gates) are not compared, and neither
    are parts the running side did not report (the worker reports only what scoring runs on).

    動いているコードが一覧と違う箇所を、部品ごとに1文で返す。合っていれば、空。
    ビルドを表す部分（commit、イメージ、時刻、ゲート）は、比べない。動いている側が報告しなかった部品も、
    比べない（ワーカーは、採点が使う部品だけを報告する）。
    """
    expected = _flat({name: value for name, value in manifest.items() if name in running})
    actual = _flat(running)
    return [
        f"{name}: the manifest says {expected.get(name)!r}, this code has {actual.get(name)!r}."
        for name in sorted(expected.keys() | actual.keys())
        if expected.get(name) != actual.get(name)
    ]


def database_differences(connection: psycopg.Connection, manifest: dict) -> list[str]:
    """Where the database differs from a manifest: the migrations applied and the approval limits in force.

    データベースが一覧と違う箇所: 適用済みの migration と、いま有効な承認の上限。
    """
    found = []
    applied = connection.execute("SELECT max(version) FROM schema_migrations").fetchone()[0]
    if applied != manifest["migrations"]:
        found.append(
            f"migrations: the manifest says {manifest['migrations']!r}, the database has {applied!r}."
        )
    limits = connection.execute("SELECT version FROM approval_limits_in_force()").fetchone()[0]
    if limits != manifest["approval_limits"]:
        wanted = manifest["approval_limits"]
        found.append(f"approval_limits: the manifest says {wanted!r}, the database has {limits!r}.")
    return found


def load(path: Path) -> dict:
    """Read a manifest file. / 一覧のファイルを読む。"""
    return json.loads(path.read_text(encoding="utf-8"))


def check_at_startup(settings: Settings, scoring_only: bool = False) -> dict | None:
    """Compare this process with the manifest it was started with; refuse to go on when they differ.

    Out: the manifest, or None when no manifest is configured (a developer's machine, a test).
    Raises `ReleaseMismatch` with the differences. The worker passes `scoring_only`.

    このプロセスを、起動のときに渡された一覧と比べる。違っていれば、先へ進まない。
    出力: 一覧。一覧が設定されていなければ None（開発者の手元、テスト）。
    違いがあれば、それを付けて `ReleaseMismatch` を出す。ワーカーは `scoring_only` を付けて呼ぶ。
    """
    if settings.release_manifest is None:
        return None
    manifest = load(settings.release_manifest)
    found = differences(manifest, components(settings, scoring_only=scoring_only))
    if found:
        raise ReleaseMismatch(found)
    return manifest
