"""The scan of a seed pack: what it finds in somebody else's code, and what it never prints.

seed pack のスキャン: 他人のコードから何を見つけるか、そして、何を決して表示しないか。
"""

import json

import pytest

from scripts import seed_scan

PAN = "4111111111111111"
ORDER_NUMBER = "4111111111111112"
SERVICE = """\
import logging
from fastapi import Depends, FastAPI

app = FastAPI()
log = logging.getLogger("svc")
API_SECRET = "s3cr3t-value-0123456789"


@app.get("/orders/{order_id}")
def one_order(order_id: str, merchant: str = Depends(caller)):
    return db.order(order_id)


@app.get("/merchants/{merchant_id}/orders")
def orders(merchant_id: str, merchant: str = Depends(caller)):
    if merchant_id != merchant:
        raise HTTPException(status_code=403)
    return db.orders(merchant_id)


@app.get("/public/{page_id}")
def page(page_id: str):
    return db.page(page_id)


def search(connection, merchant_id, text):
    query = f"SELECT * FROM orders WHERE merchant_id = '{merchant_id}' AND name LIKE '%{text}%'"
    safe = "SELECT * FROM orders WHERE merchant_id = ?"
    log.info("charge request: %s", payload)
    return connection.execute(query)
"""


@pytest.fixture
def pack(tmp_path):
    """A small service with planted problems, sample data, a log, and things the scan must leave alone.

    問題を仕込んだ小さなサービス、サンプルデータ、ログ。そして、スキャンが触ってはならないもの。
    """
    folder = tmp_path / "pack"
    (folder / "app").mkdir(parents=True)
    (folder / "data").mkdir()
    (folder / "node_modules" / "lib").mkdir(parents=True)
    (folder / "app" / "main.py").write_text(SERVICE, encoding="utf-8")
    (folder / "data" / "orders.csv").write_text(
        f"order_id,customer,card_number,cvv,order_number\nO-1,Asha,{PAN},123,{ORDER_NUMBER}\n"
        f"O-2,Ravi,{PAN[:4]} {PAN[4:8]} {PAN[8:12]} {PAN[12:]},456,{ORDER_NUMBER}\n",
        encoding="utf-8",
    )
    (folder / "app.log").write_text(f"INFO paid with {PAN} by Asha\nINFO started\n", encoding="utf-8")
    (folder / "node_modules" / "lib" / "index.js").write_text(f"const card = '{PAN}';", encoding="utf-8")
    (folder / "big.log").write_text(f"{PAN}\n" * 200_000, encoding="utf-8")
    outside = tmp_path / "outside.csv"
    outside.write_text(f"card_number\n{PAN}\n", encoding="utf-8")
    (folder / "data" / "link.csv").symlink_to(outside)
    return folder


def found(result: dict, rule: str) -> list[tuple[str, int]]:
    """Where a rule fired, as (file, line). / ルールが反応した場所を、（ファイル、行）で返す。"""
    return [(item["file"], item["line"]) for item in result["findings"] if item["rule"] == rule]


def test_scan_finds_card_data_by_the_luhn_check_and_counts_the_rows(pack):
    """Card numbers that pass the Luhn check and the column of verification values are found.

    An order number of sixteen digits that fails the check is not counted.

    Luhn の検査に通るカード番号と、確認コードの列を見つける。検査に通らない16桁の注文番号は、数えない。
    """
    result = seed_scan.scan(pack, with_tools=False)

    assert found(result, "card-data-pan") == [("app.log", 1), ("data/orders.csv", 2)]
    assert found(result, "card-data-cvv") == [("data/orders.csv", 2)]
    titles = {
        item["file"]: item["title"] for item in result["findings"] if item["rule"].startswith("card-data")
    }
    assert "(2 lines)" in titles["data/orders.csv"]
    assert result["files_read"] == 3 and "big.log" not in json.dumps(result)


def test_scan_names_the_route_that_identifies_the_caller_and_never_compares_the_owner(pack):
    """The shape of an IDOR: an ID in the path, a caller who is known, and no comparison with the owner.

    The route that refuses other merchants is not named; the route without any caller is named too,
    with other words.

    IDOR の形: パスに ID があり、呼んだ人は分かっていて、持ち主との比較がない。
    他の加盟店を断っているルートは、挙げない。呼んだ人を特定していないルートは、別の言葉で挙げる。
    """
    result = seed_scan.scan(pack, with_tools=False)

    named = {
        item["line"]: item["title"]
        for item in result["findings"]
        if item["rule"] == "route-without-owner-check"
    }
    assert sorted(named) == [9, 21]
    assert "GET /orders/{order_id}: the caller is identified, but" in named[9]
    assert "GET /public/{page_id}: the caller is not identified, and" in named[21]
    assert [(route["method"], route["path"], route["line"]) for route in result["routes"]] == [
        ("GET", "/orders/{order_id}", 9),
        ("GET", "/merchants/{merchant_id}/orders", 14),
        ("GET", "/public/{page_id}", 21),
    ]


def test_scan_tells_a_value_between_quotes_in_a_query_from_a_placeholder(pack):
    """The query that takes a caller's text between quotes is high; the one with a placeholder is not named.

    The log line that writes a whole request and the secret in the code are found too, and what
    touches cardholder data comes first in the list.

    呼んだ人の文字列を引用符のあいだに入れるクエリは「高」。プレースホルダーを使うクエリは、挙げない。
    リクエスト全体を書くログの行と、コードの中のシークレットも見つける。一覧では、カード会員データに
    触れるものが先に来る。
    """
    result = seed_scan.scan(pack, with_tools=False)

    assert found(result, "sql-value-in-quotes") == [("app/main.py", 27)]
    assert found(result, "sensitive-in-log") == [("app/main.py", 29)]
    assert found(result, "secret-in-code") == [("app/main.py", 6)]
    assert 28 not in [line for _, line in found(result, "sql-from-strings")]
    high = [item["rule"] for item in result["findings"] if item["severity"] == "high"]
    assert high[:3] == ["card-data-pan", "card-data-pan", "card-data-cvv"]
    assert (
        high.index("route-without-owner-check")
        < high.index("sql-value-in-quotes")
        < high.index("secret-in-code")
    )


def test_scan_prints_no_card_number_it_found_and_changes_nothing(pack, capsys, monkeypatch, tmp_path):
    """What the scan prints and writes holds the last four digits and never a full card number or the secret.

    The pack is exactly as it was afterwards, and the files outside the pack and in skipped
    folders were not read.

    スキャンが表示し、書き出すものに入るのは、下4桁だけ。カード番号の全桁も、シークレットも入らない。
    pack は、終わったあとも、元のまま。pack の外のファイルと、飛ばすフォルダの中のファイルは、読まない。
    """
    everything = sorted(pack.rglob("*"))
    before = {path: path.read_bytes() for path in everything if path.is_file() and not path.is_symlink()}
    report = tmp_path / "out" / "scan.json"
    monkeypatch.setattr("sys.argv", ["seed_scan", str(pack), "--no-tools", "--out", str(report)])

    assert seed_scan.main() == 0

    printed = capsys.readouterr().out + report.read_text(encoding="utf-8")
    assert "[card ending 1111]" in printed and 'API_SECRET = "[hidden, 23 characters]"' in printed
    for clear in (PAN, "4111 1111 1111 1111", "s3cr3t-value-0123456789"):
        assert clear not in printed
    assert "node_modules" not in printed and "link.csv" not in printed
    assert {path: path.read_bytes() for path in before} == before
    assert sorted(pack.rglob("*")) == everything


def test_a_tool_that_cannot_run_is_reported_and_the_scan_goes_on(pack, monkeypatch):
    """Without the scanners (no Docker, no uvx, a ruff that fails) the scan says so and still reports.

    スキャナーがなくても（Docker がない、uvx がない、ruff が失敗する）、そのことを伝え、自分の結果は報告する。
    """
    monkeypatch.setattr(seed_scan.shutil, "which", lambda name: None)

    def broken(command, seconds):
        """Stand in for a scanner that cannot start. / 起動できないスキャナーの代わり。"""
        raise OSError("not installed")

    monkeypatch.setattr(seed_scan, "run", broken)

    result = seed_scan.scan(pack, with_tools=True)

    assert result["tools"] == {
        "ruff security rules": "not run: OSError",
        "pip-audit": "not run: no requirements.txt",
        "gitleaks": "not run: docker is not installed",
    }
    assert found(result, "card-data-pan")
