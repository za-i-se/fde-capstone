"""Fixtures shared by the protection tests.

保護の部品のテストが共通で使う準備（fixture）。
"""

import json
from xml.etree import ElementTree as ET

import pandas as pd
import pytest

from riskcopilot.protection import InMemoryVault, Protector, Tokenizer, withhold_text

# Fixed test keys. Real keys come from the environment and are never written in the repository.
# テスト用の固定の鍵。本物の鍵は環境変数から読み、リポジトリには決して書かない。
TOKEN_KEY = b"test-token-key-0123456789abcdef-0123456789"
VAULT_KEY = bytes(range(32))


@pytest.fixture
def tokenizer():
    """A tokenizer with the fixed test key.

    テスト用の固定の鍵を持つ、トークンを作る部品。
    """
    return Tokenizer(TOKEN_KEY)


@pytest.fixture
def vault():
    """An empty in-memory vault with the fixed test key.

    テスト用の固定の鍵を持つ、空のメモリ上の保管庫。
    """
    return InMemoryVault(VAULT_KEY)


@pytest.fixture
def protector(tokenizer, vault):
    """A protector that withholds free text, so that these tests look at structured fields only.

    自由な文章を通さない保護の部品。ここのテストが、決まった項目だけを見るようにするため。
    """
    return Protector(tokenizer, vault, withhold_text)


def xml_record(case: ET.Element) -> dict:
    """One <Chargeback> element as a flat record: text by element name, attributes as "Element@name".

    <Chargeback> 要素1つを平らなレコードにする: 文字は要素名で、属性は "要素@名前" で入れる。
    """
    record = {}
    for child in case:
        if child.text is not None:
            record[child.tag] = child.text
        record.update({f"{child.tag}@{name}": value for name, value in child.attrib.items()})
    return record


@pytest.fixture(scope="session")
def sources(out, batch, stream):
    """Every structured source of the small dataset as (rule table name, list of clear records).

    小さいデータセットの決まった形のソースすべて。（規則の表の名前、平文のレコードのリスト）の組。
    """

    def lines(name: str) -> list[dict]:
        """A JSON-lines file of the dataset as a list of records.

        データセットの JSON lines のファイルを、レコードのリストとして読む。
        """
        return [json.loads(line) for line in (out / name).read_text(encoding="utf-8").splitlines()]

    def table(name: str) -> list[dict]:
        """A CSV file of the dataset as a list of records of strings.

        データセットの CSV ファイルを、文字列のレコードのリストとして読む。
        """
        return pd.read_csv(out / name, dtype=str, keep_default_na=False).to_dict("records")

    xml = ET.parse(out / "chargebacks_network_b.xml").getroot()  # noqa: S314 - written by our generator
    return [
        ("transactions_csv", batch.to_dict("records")),
        ("transactions_stream", stream),
        ("chargebacks_network_a", table("chargebacks_network_a.csv")),
        ("chargebacks_network_b", [xml_record(case) for case in xml]),
        ("device_gateway_logs", lines("device_gateway_logs.jsonl")),
        ("complaints_text", lines("complaints/complaints_text.jsonl")),
        ("merchants", table("reference/merchants.csv")),
    ]
