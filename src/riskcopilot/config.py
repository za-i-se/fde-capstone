"""Runtime configuration.

Every setting comes from an environment variable (or a local, git-ignored .env file),
so the same image runs unchanged on a laptop, in CI and in staging.
Secrets are never given a default value here.

実行時の設定。

設定はすべて環境変数（または git 対象外のローカルの .env）から読む。
そのため同じイメージが、手元でも CI でもステージングでも、変更なしで動く。
シークレットには、ここで既定値を与えない。
"""

from functools import lru_cache
from pathlib import Path

from pydantic import AwareDatetime, SecretStr, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    """The settings the application reads from the environment (see the top of this file).

    アプリが環境変数から読む設定（詳しくはこのファイルの先頭の説明）。
    """

    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    app_env: str = "local"  # local | ci | staging

    # "Now" for everything that depends on the current time (deadlines, queues). Unset: the real
    # time. The generated dataset is built around a fixed moment, 2026-12-02T00:00:00Z; setting
    # APP_NOW to it makes the deadlines of the demo data meaningful on any day.
    # 現在時刻に左右されるもの（期限、キュー）のための「今」。未設定なら、本当の時刻。
    # 生成したデータセットは、決まった時点（2026-12-02T00:00:00Z）を中心に作ってある。APP_NOW を
    # それにすると、デモのデータの期限が、いつ動かしても意味を持つ。
    app_now: AwareDatetime | None = None

    # Keys of the protection layer. `SecretStr` keeps them out of logs and error messages.
    # They are optional here so that parts which do not protect data (the health check) start
    # without them; `build_protector` refuses to work when they are missing.
    # 保護の層の鍵。`SecretStr` にしておくと、ログやエラーメッセージに出ない。
    # ここでは省略できるようにしてある。データを保護しない部分（ヘルスチェック）が、鍵なしで
    # 起動できるようにするため。鍵がなければ `build_protector` が動作を拒否する。
    token_hmac_key: SecretStr | None = None
    vault_enc_key: SecretStr | None = None

    # PostgreSQL. Two logins: the owner (migrations and ingestion, the only process that sees clear
    # data and writes the vault) and the application role (worker and API, no access to the vault).
    # PostgreSQL。ログインは2つ: 持ち主（表の変更と取り込み。平文を見て保管庫に書く唯一のプロセス）と、
    # アプリ用の役割（ワーカーと API。保管庫には触れない）。
    postgres_host: str = "127.0.0.1"
    postgres_port: int = 5432
    postgres_db: str = "riskcopilot"
    postgres_user: str = "riskcopilot"
    postgres_password: SecretStr | None = None
    app_db_user: str = "riskcopilot_app"
    app_db_password: SecretStr | None = None
    # The role a dashboard reads with: the views of the schema `metrics` and nothing else
    # (riskcopilot.monitoring.reader). Without a password the role is not made.
    # ダッシュボードが読むときの役割: schema `metrics` の view だけを読める（riskcopilot.monitoring.reader）。
    # パスワードがなければ、役割は作らない。
    metrics_db_user: str = "riskcopilot_metrics"
    metrics_db_password: SecretStr | None = None
    # How many database connections the API keeps at most. A request holds one from start to end,
    # except a copilot answer, which gives it back while the model thinks (riskcopilot.db.lent,
    # ADR 0042). With that, 40 served 300 people at once with no failure (docs/evidence/load-test.json).
    # API が持つデータベースの接続の、最大の数。リクエストは、最初から最後まで1本を持つ。ただし、
    # コパイロットの答えは、モデルが考えるあいだ返す（riskcopilot.db.lent、ADR 0042）。
    # そうしてから、40 本で同時 300 人に失敗なく応えた（docs/evidence/load-test.json）。
    db_pool_max: int = 40
    # How many requests the API works on at once (threads). A copilot answer keeps its thread while
    # the model thinks, but gives its connection back (riskcopilot.db.lent), so there can be many
    # more threads than connections. The default of the web framework is 40.
    # API が同時に処理するリクエストの数（スレッド）。コパイロットの答えは、モデルが考えるあいだもスレッドを
    # 使うが、接続は返す（riskcopilot.db.lent）。だから、スレッドは接続よりずっと多くてよい。
    # フレームワークの既定は 40。
    api_threads: int = 200

    # The password the demo users log in with. Set by `make setup`; never in the repository.
    # 見本の利用者がログインに使うパスワード。`make setup` が設定する。リポジトリには入れない。
    demo_user_password: SecretStr | None = None

    # The event stream (Redpanda locally): "host:port" of a Kafka-protocol broker.
    # The address is numeric on purpose: "localhost" is tried over IPv6 first, where nothing listens.
    # イベントストリーム（手元では Redpanda）: Kafka のプロトコルを話すブローカーの "ホスト:ポート"。
    # わざと数字のアドレスにしてある。"localhost" だと、何も待ち受けていない IPv6 が先に試される。
    kafka_bootstrap: str = "127.0.0.1:19092"
    # The topic the scoring worker reads; its dead letters go to the same name with ".dead-letters".
    # A drill gives the worker a topic of its own this way, through the worker's real entry point.
    # 採点ワーカーが読むトピック。dead-letter は、同じ名前に ".dead-letters" を付けたトピックへ送る。
    # 訓練では、これでワーカーに専用のトピックを与える。ワーカーの本物の入口をそのまま使える。
    transactions_topic: str = "transactions.v1"
    # Where the intake sends the transactions of a source file an administrator handed over.
    # False: it scores them itself, at once, so it also works where there is no broker (a laptop
    # without the stream, a test). True: it publishes them to the event stream and the worker scores
    # them, the same way as every other transaction (staging; ADR 0043).
    # 管理者が渡したソースのファイルの取引を、intake がどこへ送るか。
    # False: intake がその場で採点する。ブローカーがない場所（ストリームなしのノート PC、テスト）でも動く。
    # True: イベントストリームに出し、worker が採点する。ほかの取引と同じ道（staging。ADR 0043）。
    source_files_to_stream: bool = False

    # Search. The vector database (Qdrant) holds vectors and IDs; the embedding model runs on this
    # machine and its file is kept in `embedding_cache_dir` (downloaded once, 66 MB).
    # 検索。ベクトル DB（Qdrant）が持つのは、ベクトルと ID。embedding のモデルはこのマシンの上で動き、
    # そのファイルは `embedding_cache_dir` に置く（一度だけダウンロードする。66 MB）。
    qdrant_url: str = "http://127.0.0.1:6333"
    qdrant_collection: str = "chunks"
    embedding_model: str = "BAAI/bge-small-en-v1.5"
    embedding_cache_dir: Path = Path(".cache/embedding-models")

    # The language model. The key is read from the environment or `.env` and never written anywhere
    # else. Without a key the copilot still answers, in degraded mode. Tests and CI use a stand-in.
    # 言語モデル。鍵は、環境変数か `.env` から読み、ほかのどこにも書かない。鍵がなくても、コパイロットは
    # 劣化モードで答える。テストと CI は、代役を使う。
    openai_api_key: SecretStr | None = None
    llm_model: str = "gpt-6-luna"
    llm_timeout_seconds: float = 30.0
    # The most tokens one answer may use (what the model reasons counts too). A copilot answer uses
    # about 400 and a letter about 1,000 (measured), so 4,000 never cuts an honest answer and an
    # answer that runs away costs at most this much. A cut-off answer is a failed call.
    # 1つの答えが使えるトークンの上限（モデルの推論の分も数える）。コパイロットの答えは約 400、手紙は
    # 約 1,000（計測）。だから 4,000 は、ふつうの答えを切らない。暴走した答えの費用も、ここまで。
    # 途中で切れた答えは、失敗した呼び出しとして扱う。
    llm_max_output_tokens: int = 4000
    # When the provider keeps failing: after this many failed calls in a row the gateway stops
    # calling it for the pause and answers in degraded mode at once (see `llm.gateway.Breaker`).
    # プロバイダーの失敗が続くとき: この回数だけ続けて失敗したら、窓口は、待ち時間のあいだ呼び出しをやめ、
    # すぐに劣化モードで答える（`llm.gateway.Breaker` を参照）。
    llm_breaker_failures: int = 3
    llm_breaker_pause_seconds: float = 30.0
    # How many calls a day the model may answer (None: no limit). Set where other people can reach the system.
    # モデルが1日に答えてよい呼び出しの数（None: 上限なし）。ほかの人がシステムに届く環境で設定する。
    llm_daily_call_limit: int | None = None

    # Evidence submitted from the console. The API puts each file, unopened, into this folder; the
    # intake reads it from there and deletes it (see `riskcopilot.ingestion.intake`). The folder
    # holds clear files for a short time and is not part of the repository.
    # コンソールから出された証拠。API は、ファイルを開かずに、このフォルダに置く。取り込みの処理が、
    # そこから読んで、消す（`riskcopilot.ingestion.intake` を参照）。このフォルダには、短いあいだ
    # 平文のファイルが置かれる。リポジトリには含めない。
    upload_inbox_dir: Path = Path("data/uploads/inbox")

    # Agent to agent (A2A, ADR 0039). When a case is closed as fraud, the fraud side asks the dispute
    # agent, a service of its own, to bring the related disputes up to date. The address of that
    # agent (None: nothing is sent; the requests wait in the outbox), the token both sides share,
    # the dispute agent's private key that signs its Agent Card, and the public key the fraud side
    # checks the card with. Each side needs only its own: the fraud side never holds the private key.
    # エージェント同士（A2A、ADR 0039）。ケースが不正として閉じられたら、不正の側が、別のサービスである
    # dispute のエージェントに、関係する dispute を最新にするよう頼む。そのエージェントの住所（None: 何も
    # 送らない。依頼は outbox で待つ）、両側が共有する token、dispute のエージェントが Agent Card に署名する
    # 秘密鍵、不正の側がカードを確かめる公開鍵。どちらの側も、自分の分だけを持つ: 不正の側は秘密鍵を持たない。
    dispute_agent_url: str | None = None
    a2a_token: SecretStr | None = None
    a2a_signing_key: SecretStr | None = None
    a2a_card_public_key: str | None = None

    # Tracing (see `riskcopilot.tracing`). Where spans are sent, as an OTLP/HTTP address such as
    # http://127.0.0.1:6006/v1/traces; unset: no tracing. And the share of transactions that are
    # traced from ingestion on (every transaction that raises an alert is traced in any case).
    # `trace_project` is the name the trace viewer files the traces under.
    # トレース（`riskcopilot.tracing` を参照）。スパンの送り先（OTLP/HTTP のアドレス）。
    # 未設定なら、トレースしない。
    # そして、取り込みから追う取引の割合（アラートが出た取引は、どのみちすべて追う）。
    # `trace_project` は、トレースの画面がトレースをまとめる名前。
    trace_endpoint: str | None = None
    trace_sample_ratio: float = 0.05
    trace_project: str = "riskcopilot"

    # The manifest of the release this process belongs to (see `riskcopilot.release`). When it is
    # set, the API and the worker compare themselves with it at start and do not start if they
    # differ. Unset on a developer's machine and in tests.
    # このプロセスが属するリリースの一覧（`riskcopilot.release` を参照）。設定されていれば、API とワーカーは
    # 起動のときに自分を一覧と比べ、違っていれば起動しない。開発者の手元とテストでは、設定しない。
    release_manifest: Path | None = None

    # The port a process serves its own numbers on for Prometheus (None: it serves none), and the
    # address it listens on there. The API and the worker are two processes and get two ports.
    # プロセスが、自分の数字を Prometheus 向けに出すポート（None: 出さない）と、そこで待ち受ける
    # アドレス。API と worker は別のプロセスなので、ポートも別にする。
    metrics_port: int | None = None
    metrics_host: str = "127.0.0.1"

    @field_validator("release_manifest", mode="before")
    @classmethod
    def _empty_means_none(cls, value: object) -> object:
        """An empty RELEASE_MANIFEST means "no manifest" (an image built without one sets it to "").

        空の RELEASE_MANIFEST は、「一覧なし」を意味する（一覧なしでビルドしたイメージは、"" を設定する）。
        """
        return None if value == "" else value


@lru_cache
def get_settings() -> Settings:
    """The settings, read once and then cached. Tests call `get_settings.cache_clear()` to read again.

    設定を返す。読むのは最初の1回だけで、あとはキャッシュを使う。
    テストでは `get_settings.cache_clear()` で読み直させる。
    """
    return Settings()
