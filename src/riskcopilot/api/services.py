"""What the API works with: the database pool, the access check, the workflow, search, the model.

One `Services` object is built when the application starts and is shared by all requests.
Expensive parts (the pool, the name detector) are created on first use, so that the health check
and the tests of single routes start without them.

API が使うもの: データベースの接続のプール、権限の検査、ワークフロー、検索、モデル。

`Services` は、アプリの起動時に1つ作り、すべてのリクエストで共有する。重い部品（プール、氏名の検出）は、
最初に使うときに作る。ヘルスチェックや、個々のルートのテストが、それらなしで起動できるようにするため。
"""

import base64
import re
import threading
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import datetime
from functools import cached_property

from psycopg_pool import ConnectionPool

from riskcopilot.access.control import Access
from riskcopilot.actions.simulator import Simulator
from riskcopilot.actions.workflow import Workflow
from riskcopilot.config import Settings
from riskcopilot.copilot.chat import Copilot
from riskcopilot.copilot.tools import Toolbox
from riskcopilot.db.connection import app_conninfo
from riskcopilot.disputes.deadlines import now_for
from riskcopilot.llm.gateway import LlmGateway, build_gateway
from riskcopilot.protection.tokens import Kind
from riskcopilot.retrieval.search import Retriever
from riskcopilot.scoring.model import LinearModel

_LOCK = threading.Lock()
# Tokens (EML_xxxxxxxxxxxxxxxx) and record IDs (CB-77812, M-20431, CUST-55099697, RING-97ec3f5705).
# トークンと、記録の ID。
_REFERENCES = re.compile(r"\b(?:[A-Z]{2,3}_[a-z2-7]{16}|[A-Z]{1,5}-[0-9a-f]{3,})\b")


@dataclass
class Services:
    """The shared parts of the API. Tests replace `retriever`, `gateway` and `finds_names`.

    API の共有の部品。テストでは、`retriever`、`gateway`、`finds_names` を差し替える。
    """

    settings: Settings
    database: str | None = None
    retriever: Retriever | None = None
    gateway: LlmGateway | None = None
    finds_names: Callable[[str], bool] | None = None
    simulator: Simulator = field(default_factory=Simulator)
    _pool: ConnectionPool | None = field(default=None, repr=False)

    @classmethod
    def from_settings(cls, settings: Settings) -> "Services":
        """The services that the settings describe. Nothing is contacted or even looked up yet.

        The application must start without database settings (the health check, a build that only
        imports it), so the connection string is worked out when it is first needed.

        設定どおりの部品。まだどこにもつながず、設定も調べない。
        アプリは、データベースの設定がなくても起動できなければならない（ヘルスチェック、読み込むだけのビルド）。
        だから、接続の文字列は、最初に必要になったときに組み立てる。
        """
        return cls(settings)

    @cached_property
    def conninfo(self) -> str:
        """The connection string of the application role: the one passed in, or the one of the settings.

        アプリ用の役割の接続の文字列: 渡されたもの。なければ、設定から組み立てたもの。
        """
        return self.database or app_conninfo(self.settings)

    @cached_property
    def access(self) -> Access:
        """The access check; refusals are recorded on connections of their own.

        権限の検査。断ったことは、専用の接続で記録する。
        """
        return Access(self.conninfo)

    @cached_property
    def workflow(self) -> Workflow:
        """The approval workflow on the simulator. / シミュレーターにつないだ、承認ワークフロー。"""
        return Workflow(self.access, self.simulator)

    @property
    def pool(self) -> ConnectionPool:
        """The connection pool of the application role, opened on first use (once, whatever the threads do).

        アプリ用の役割の接続のプール。最初に使うときに開く（スレッドがどう動いても、1回だけ）。
        """
        with _LOCK:
            if self._pool is None:
                self._pool = ConnectionPool(
                    self.conninfo, min_size=1, max_size=self.settings.db_pool_max, open=False
                )
                self._pool.open()
            return self._pool

    @cached_property
    def vault_key(self) -> bytes:
        """The key that decrypts unmasked values. Only this process and ingestion hold it.

        マスクを解除した値を復号する鍵。持っているのは、このプロセスと取り込みだけ。
        """
        if self.settings.vault_enc_key is None:
            raise RuntimeError("VAULT_ENC_KEY must be set (run `make setup`)")
        return base64.urlsafe_b64decode(self.settings.vault_enc_key.get_secret_value())

    @cached_property
    def search(self) -> Retriever:
        """Hybrid search as configured, or the retriever a test passed in.

        設定どおりのハイブリッド検索。テストが渡した検索の部品があれば、それ。
        """
        if self.retriever is not None:
            return self.retriever
        from riskcopilot.retrieval.__main__ import build

        return Retriever(*build(self.settings))

    @cached_property
    def llm(self) -> LlmGateway:
        """The LLM gateway as configured, or the one a test passed in.

        設定どおりの LLM の窓口。テストが渡した窓口があれば、それ。
        """
        return self.gateway or build_gateway(self.settings)

    @cached_property
    def names(self) -> Callable[[str], bool]:
        """Says whether a text holds a person's name (Presidio; loaded on first use).

        文章に人の氏名があるかどうかを答える（Presidio。最初に使うときに読み込む）。
        """
        if self.finds_names is not None:
            return self.finds_names
        from riskcopilot.protection.presidio_detector import DEFAULT_MODEL, PresidioDetector

        detector = PresidioDetector(DEFAULT_MODEL)

        def holds_a_name(text: str) -> bool:
            """Whether the detector sees a name once tokens and record IDs are taken out.

            Analysts write notes with tokens and IDs, and the model sometimes takes those for
            names; they are replaced by a neutral word before it looks.

            トークンと記録の ID を取り除いたうえで、検出の部品が氏名を見つけるかどうか。
            アナリストは、メモをトークンと ID で書く。モデルは、それを氏名と取り違えることがあるので、
            見る前に、当たり障りのない語に置き換える。
            """
            plain = _REFERENCES.sub("it", text)
            return any(span.kind == Kind.NAME for span in detector.detect(plain))

        return holds_a_name

    @cached_property
    def scorer_model(self) -> LinearModel:
        """The fraud model of this release, for its thresholds (read once from its file).

        このリリースの不正検知モデル。しきい値を知るために使う（ファイルから1回だけ読む）。
        """
        return LinearModel.load()

    @cached_property
    def copilot(self) -> Copilot:
        """The chat, on the same access check, workflow, search and model as everything else.

        チャット。権限の検査、ワークフロー、検索、モデルは、ほかのすべてと同じものを使う。
        """
        return Copilot(self.access, self.llm, Toolbox(self.access, self.workflow, self.search, self.llm))

    def now(self) -> datetime:
        """The moment to treat as now for deadlines and windows (APP_NOW, or the real time).

        期限や期間の計算で「今」として扱う時点（APP_NOW。なければ、本当の時刻）。
        """
        return now_for(self.settings)

    def close(self) -> None:
        """Close the pool if it was opened. / プールを開いていたら、閉じる。"""
        if self._pool is not None:
            self._pool.close()
            self._pool = None
