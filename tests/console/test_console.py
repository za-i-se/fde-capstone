"""The console: how it is served, and what its files may and may not contain (UI-01 to UI-05, SEC-12).

The page itself is checked in a browser (docs/evidence/console-browser-check.md). These tests
hold what must stay true whoever edits the files next: the page is built from text only, loads
nothing from outside, keeps nothing in the browser, and calls only routes that exist.

コンソール: どう配るかと、そのファイルに入れてよいもの・いけないもの（UI-01〜05、SEC-12）。

ページそのものは、ブラウザで確かめる（docs/evidence/console-browser-check.md）。ここのテストは、次に誰が
ファイルを直しても守られるべきことを押さえる: ページを文字だけから組み立てる、外から何も読み込まない、
ブラウザに何も残さない、存在するルートだけを呼ぶ。
"""

import os
import re
import shutil
import subprocess
from html.parser import HTMLParser
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from riskcopilot.api.main import SECURITY_HEADERS, create_app
from riskcopilot.api.services import Services
from riskcopilot.config import Settings
from riskcopilot.console import INDEX, STATIC

SCRIPTS = sorted((STATIC / "js").glob("*.js"))
PAGE_FILES = [INDEX, STATIC / "console.css", *SCRIPTS]
JAPANESE = re.compile(r"[぀-ヿ一-鿿]")
# Ways to turn a string into markup or code, and places in the browser that outlive the page.
# 文字列をマークアップやコードに変える方法と、ページより長生きする、ブラウザの中の置き場所。
FORBIDDEN_IN_SCRIPTS = {
    "markup from a string": r"\.innerHTML\b|\.outerHTML\b|insertAdjacentHTML|document\.write|DOMParser",
    "code from a string": r"\beval\s*\(|new\s+Function\s*\(|setTimeout\s*\(\s*[\"'`]",
    "an inline style": r"setAttribute\(\s*[\"']style|\.style\.|cssText",
    "storage in the browser": r"localStorage|sessionStorage|indexedDB|document\.cookie",
}


@pytest.fixture(scope="module")
def browser():
    """A browser on an application that has no database settings: the console is served without one.

    データベースの設定がないアプリにつないだブラウザ: コンソールは、データベースなしで配られる。
    """
    bare = Settings(_env_file=None, app_db_password=None, postgres_password=None, vault_enc_key=None)
    return TestClient(create_app(Services.from_settings(bare)))


class Page(HTMLParser):
    """Collects what the page loads and anything written inline.

    ページが読み込むものと、インラインの記述を集める。
    """

    def __init__(self) -> None:
        """Start with nothing seen. / 何も見ていない状態から始める。"""
        super().__init__()
        self.loads: list[str] = []
        self.inline: list[str] = []
        self._inside = ""

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        """Record sources, links, inline styles and inline event handlers.

        読み込み元、リンク、インラインのスタイル、インラインのイベント処理を記録する。
        """
        named = dict(attrs)
        self._inside = tag
        self.loads += [value for name, value in attrs if name in ("src", "href") and value]
        self.inline += [f"{tag} {name}" for name, _ in attrs if name == "style" or name.startswith("on")]
        if tag == "style" or (tag == "script" and "src" not in named):
            self.inline.append(tag)

    def handle_endtag(self, tag: str) -> None:
        """Leave the element. / 要素から出る。"""
        self._inside = ""

    def handle_data(self, data: str) -> None:
        """Record text inside a script element. / script 要素の中の文字を記録する。"""
        if self._inside == "script" and data.strip():
            self.inline.append("script text")


def test_the_page_and_its_files_are_served_with_the_security_headers(browser):
    """The page, a script, the style sheet and the icon are served, never cached, under the content policy.

    ページ、スクリプト、スタイルシート、アイコンが配られる。どれもキャッシュさせず、内容の取り扱いの方針が付く。
    """
    kinds = {
        "/": "text/html",
        "/static/js/app.js": "javascript",
        "/static/console.css": "text/css",
        "/favicon.ico": "image/svg+xml",
    }
    for path, kind in kinds.items():
        answer = browser.get(path)
        assert answer.status_code == 200, path
        assert kind in answer.headers["content-type"], path
        for name, value in SECURITY_HEADERS.items():
            assert answer.headers[name] == value, (path, name)
    policy = SECURITY_HEADERS["Content-Security-Policy"]
    assert "default-src 'self'" in policy
    assert "unsafe" not in policy


def test_nothing_outside_the_static_folder_is_served(browser):
    """A path that climbs out of the folder, and a file that is not there, are both "not found".

    フォルダの外に出ようとするパスも、存在しないファイルも、「見つからない」になる。
    """
    for path in ("/static/%2e%2e/__init__.py", "/static/..%2f..%2fconfig.py", "/static/js/missing.js"):
        assert browser.get(path).status_code == 404, path


def test_the_page_has_nothing_inline_and_loads_only_its_own_files():
    """No inline script, style or event handler; every file the page loads is under /static.

    インラインのスクリプト・スタイル・イベント処理がない。ページが読み込むファイルは、すべて /static の下。
    """
    page = Page()
    page.feed(INDEX.read_text(encoding="utf-8"))

    assert page.inline == []
    assert page.loads
    assert all(target.startswith("/static/") for target in page.loads)


def test_the_files_load_nothing_from_another_site():
    """No file of the console names an outside address (the SVG namespace is a name, not a download).

    コンソールのどのファイルにも、外部のアドレスがない（SVG の名前空間は名前であって、ダウンロードではない）。
    """
    for file in PAGE_FILES:
        text = file.read_text(encoding="utf-8").replace("http://www.w3.org/2000/svg", "")
        assert not re.search(r"https?://|//[a-z0-9.-]+\.[a-z]{2,}/", text), file.name
    sheet = (STATIC / "console.css").read_text(encoding="utf-8")
    assert "url(" not in sheet
    assert "@import" not in sheet


def test_the_scripts_build_the_page_from_text_and_keep_nothing_in_the_browser():
    """No script turns a string into markup or code, sets an inline style, or stores anything in the browser.

    どのスクリプトも、文字列をマークアップやコードに変えず、インラインのスタイルを設定せず、
    ブラウザに何も保存しない。
    """
    for script in SCRIPTS:
        text = script.read_text(encoding="utf-8")
        for what, pattern in FORBIDDEN_IN_SCRIPTS.items():
            assert not re.search(pattern, text), f"{script.name}: {what}"


def test_only_one_script_calls_the_server_and_it_marks_every_request():
    """`fetch` appears in api.js only, which sends the console header and the cookie of this site only.

    `fetch` があるのは api.js だけ。api.js は、コンソールのヘッダーと、このサイトの Cookie だけを送る。
    """
    callers = [script.name for script in SCRIPTS if re.search(r"\bfetch\s*\(", script.read_text("utf-8"))]
    api = (STATIC / "js" / "api.js").read_text(encoding="utf-8")

    assert callers == ["api.js"]
    assert '"X-Requested-With": CONSOLE_HEADER' in api
    assert 'credentials: "same-origin"' in api
    assert 'const CONSOLE_HEADER = "riskcopilot-console"' in api


def test_every_route_the_console_calls_exists(browser):
    """Each API path written in a script matches a route of the application.

    スクリプトに書かれた API のパスは、どれも、アプリのルートのどれかに一致する。
    """
    described = [path for path in browser.app.openapi()["paths"] if path.startswith("/api/")]
    routes = [re.compile(re.sub(r"\{[^}]*\}", "[^/]+", path) + "$") for path in described]
    called: set[str] = set()
    for script in SCRIPTS:
        for path in re.findall(r"[\"'`](/api/[^\"'`?]*)", script.read_text(encoding="utf-8")):
            called.add(re.sub(r"\$\{[^}]*\}", "1", path))

    assert len(called) >= 15
    for path in sorted(called):
        assert any(route.match(path) for route in routes), path


def test_every_function_of_the_scripts_is_explained_in_both_languages():
    """Each named function, class and method has a comment block above it, in English and in Japanese.

    名前のある関数・クラス・メソッドには、どれも、直前に英語と日本語の説明がある。
    """
    declared = re.compile(
        r"^[ \t]*(?:export\s+)?(?:async\s+)?(?:function\s+\w+|class\s+\w+|constructor)\b"
        r"|^[ \t]*const\s+\w+\s*=\s*(?:async\s*)?\([^)]*\)\s*=>",
        re.MULTILINE,
    )
    for script in SCRIPTS:
        text = script.read_text(encoding="utf-8")
        assert JAPANESE.search(text.split("*/")[0]), f"{script.name}: the file comment"
        for found in declared.finditer(text):
            before = text[: found.start()].rstrip()
            name = found.group(0).strip()
            assert before.endswith("*/"), f"{script.name}: {name} has no comment"
            comment = before[before.rindex("/**") :]
            assert JAPANESE.search(comment), f"{script.name}: {name} has no Japanese"
            assert re.search(r"[A-Za-z]{4,}", comment), f"{script.name}: {name} has no English"


def test_the_logic_of_the_page_passes_its_own_tests():
    """The scripts' own tests (dates, amounts, the five-minute limit, the graph layout, API errors) pass.

    They run in Node. Without Node they are skipped, unless REQUIRE_NODE=1 (set in CI).

    スクリプト自身のテスト（日時、金額、5 分の上限、グラフの配置、API のエラー）が通る。
    Node で動かす。Node がなければ飛ばす。ただし REQUIRE_NODE=1（CI で設定する）のときは、失敗にする。
    """
    node = shutil.which("node")
    if node is None:
        if os.environ.get("REQUIRE_NODE") == "1":
            pytest.fail("REQUIRE_NODE=1 but node is not installed")
        pytest.skip("node is not installed")
    tests = sorted(str(path) for path in Path(__file__).parent.glob("*.test.mjs"))

    done = subprocess.run([node, "--test", *tests], capture_output=True, text=True, timeout=120)  # noqa: S603

    assert tests
    assert done.returncode == 0, done.stdout[-3000:] + done.stderr[-1000:]


def test_every_script_of_the_page_can_be_loaded(tmp_path):
    """Every script of the console parses as a module.

    One script that does not parse leaves the whole page empty: the browser loads none of them.
    A script without a test of its own was once committed with a comma missing, and no test saw it.
    They are checked in Node. Without Node this is skipped, unless REQUIRE_NODE=1 (set in CI).

    コンソールのスクリプトは、すべてモジュールとして解析できる。解析できないスクリプトが1つあると、ブラウザはどれも読み込まず、ページ全体が
    空になる。自分のテストを持たないスクリプトが、カンマが1つ抜けたまま commit され、どのテストも
    気づかなかったことがある。Node で確かめる。Node がなければ飛ばす。ただし REQUIRE_NODE=1（CI で
    設定する）のときは、失敗にする。
    """
    node = shutil.which("node")
    if node is None:
        if os.environ.get("REQUIRE_NODE") == "1":
            pytest.fail("REQUIRE_NODE=1 but node is not installed")
        pytest.skip("node is not installed")
    assert SCRIPTS
    for script in SCRIPTS:
        copy = tmp_path / f"{script.stem}.mjs"
        copy.write_text(script.read_text(encoding="utf-8"), encoding="utf-8")
        done = subprocess.run([node, "--check", str(copy)], capture_output=True, text=True, timeout=60)  # noqa: S603
        assert done.returncode == 0, f"{script.name} does not parse: {done.stderr[-600:]}"
