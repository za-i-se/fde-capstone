"""Fixtures shared by the protection tests.

保護の部品のテストが共通で使う準備（fixture）。
"""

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
    """A protector that withholds free text, as the application does until step 2b.

    自由な文章を通さない保護の部品。ステップ 2b まで、アプリも同じ動作をする。
    """
    return Protector(tokenizer, vault, withhold_text)
