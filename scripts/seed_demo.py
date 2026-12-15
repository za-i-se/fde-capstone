"""Fill an empty deployment with the small synthetic dataset, from nothing to a console that can be used.

    python -m scripts.seed_demo                 # everything, once; does nothing if data is already there
    python -m scripts.seed_demo --outcomes 150  # how many cases the simulated analysts close

A deployed environment starts empty. Only synthetic data goes into it, and it is protected,
scored and indexed there, with the environment's own keys. This runs the steps of the README in
one process and in order:

1. bring the database up to date (migrations, the application's role, the dashboards' role);
2. get the dataset: the full synthetic one (60,000 transactions) from a private address given in
   the environment (SEED_DATA_URL), or else the small one (6,000), generated on the spot;
3. protect and ingest every source; the transactions pass through a scoring worker exactly as in
   operation, over the event stream if a broker is configured for this run, otherwise in memory;
4. build the search indexes (chunks in the database, vectors in Qdrant);
5. create the demo users and set their password from the environment;
6. close the oldest cases as simulated analysts, so that outcomes can be counted.

It needs the same settings as the application (database, keys, Qdrant) and reads them from the
environment, which in a deployment comes from the platform's secret store. It prints counts,
never a value.

Running it again repairs instead of repeating: a database that already holds transactions is not
ingested into a second time, but the search indexes, the demo users and the outcomes are brought
to where they should be. That is also what to run after the vector database lost its disk.

空の配備先を、小さい合成データセットで満たす。何もない状態から、使えるコンソールまで。

配備した環境は、空で始まる。入れるのは合成データだけで、保護・採点・索引づくりは、その環境の中で、
その環境の鍵で行う。README の手順を、1つのプロセスで順番に実行する:

1. データベースを最新にする（migration、アプリ用の役割、ダッシュボード用の役割）。
2. データセットを用意する: 環境変数（SEED_DATA_URL）で非公開のアドレスが渡されていれば、そこから全体の
   合成データセット（取引 60,000 件）を取る。なければ、小さいもの（6,000 件）をその場で作る。
3. すべてのソースを保護して取り込む。取引は、運用とまったく同じように、採点の worker を通る。この実行に
   ブローカーが設定されていればイベントストリームを通し、なければメモリの中で通す。
4. 検索の索引を作る（チャンクはデータベース、ベクトルは Qdrant）。
5. 見本の利用者を作り、環境変数のパスワードを設定する。
6. 古いケースを、模擬のアナリストとして閉じる。outcome を数えられるようにするため。

アプリと同じ設定（データベース、鍵、Qdrant）が要る。環境変数から読む。配備先では、platform の secret store
から来る。表示するのは件数だけで、値は表示しない。

もう一度動かすと、繰り返すのではなく、直す: すでに取引が入っているデータベースには、2回目の取り込みをしない。
検索の索引、見本の利用者、outcome は、あるべき状態にそろえる。ベクトル DB がディスクを失ったあとに
動かすのも、これ。
"""

import argparse
import base64
import logging
import os
import sys
import tarfile
import tempfile
import urllib.request
from pathlib import Path

import psycopg

from datagen.build import generate, write
from datagen.config import GenConfig
from datagen.paysim import synthetic_base
from riskcopilot.access.control import Access
from riskcopilot.access.sessions import set_password
from riskcopilot.access.users import DEMO_USERS, seed_demo_users
from riskcopilot.config import Settings, get_settings
from riskcopilot.correlation.store import correlate
from riskcopilot.db.connection import app_conninfo, owner_conninfo
from riskcopilot.db.migrate import migrate
from riskcopilot.disputes.deadlines import now_for
from riskcopilot.ingestion.runner import SOURCES, ingest_source
from riskcopilot.log_safety import install_log_redaction
from riskcopilot.monitoring.reader import ensure_reader
from riskcopilot.protection import Tokenizer
from riskcopilot.protection.presidio_detector import DEFAULT_MODEL, PresidioDetector
from riskcopilot.retrieval.__main__ import build
from riskcopilot.retrieval.indexer import status, sync_chunks, sync_vectors
from riskcopilot.scoring.history import rebuild_state
from riskcopilot.scoring.model import LinearModel
from riskcopilot.scoring.scorer import Scorer
from riskcopilot.stream import TRANSACTIONS_TOPIC
from riskcopilot.stream.memory import InMemoryBroker
from riskcopilot.worker import GROUP, run
from training.simulated_outcomes import fraud_transactions, simulate

logger = logging.getLogger("riskcopilot.seed")

# Where the full synthetic dataset can be fetched from, as a packed folder `generated/` (a private,
# time-limited address; it is a secret, because whoever has it can read the file). Unset: the small
# dataset is generated instead.
# 全体の合成データセットを取りに行く場所。フォルダー `generated/` をまとめたファイル（非公開で、期限つきの
# アドレス。持っている人はファイルを読めるので、シークレットとして扱う）。
# 未設定なら、小さいデータセットを作る。
DATA_URL = "SEED_DATA_URL"


def dataset(folder: Path) -> Path:
    """Put the dataset to ingest under `folder` and return where it is.

    With an address in the environment: download the packed dataset and unpack it (only plain
    files and folders inside `folder` are taken from the archive). Without one: generate the small
    dataset. The address is never logged.

    取り込むデータセットを `folder` の下に置き、その場所を返す。

    環境変数にアドレスがあれば: まとめたデータセットをダウンロードして展開する
    （アーカイブからは、`folder` の中に収まる、ふつうのファイルとフォルダーだけを取り出す）。
    なければ: 小さいデータセットを作る。
    アドレスは、ログに書かない。
    """
    address = os.environ.get(DATA_URL, "")
    if not address:
        config = GenConfig.small()
        generated = generate(config, synthetic_base(config.n_transactions * 2, config.seed))
        write(generated, config, folder, "synthetic-base")
        logger.info("generated the small dataset (%d transactions)", config.n_transactions)
        return folder
    if not address.startswith("https://"):
        raise ValueError(f"{DATA_URL} must be an https address")
    packed = folder / "dataset.tar.gz"
    with urllib.request.urlopen(address, timeout=120) as answer, packed.open("wb") as out:  # noqa: S310
        while block := answer.read(1 << 20):
            out.write(block)
    with tarfile.open(packed) as archive:
        archive.extractall(folder, filter="data")
    packed.unlink()
    logger.info("fetched the full dataset (%d files)", sum(1 for path in folder.rglob("*") if path.is_file()))
    return folder / "generated"


def needed(settings: Settings) -> list[str]:
    """The settings this run cannot do without and that are missing.

    この実行に欠かせないのに、欠けている設定。
    """
    wanted = {
        "POSTGRES_PASSWORD": settings.postgres_password,
        "APP_DB_PASSWORD": settings.app_db_password,
        "TOKEN_HMAC_KEY": settings.token_hmac_key,
        "VAULT_ENC_KEY": settings.vault_enc_key,
        "DEMO_USER_PASSWORD": settings.demo_user_password,
    }
    return [name for name, value in wanted.items() if value is None]


def seed(settings: Settings, outcomes: int, folder: Path) -> dict:
    """Run the six steps. Out: the counts of what is there afterwards.

    A database that already holds transactions is not ingested into again; the steps after
    ingestion (indexes, users, outcomes) only add what is missing, so a second run repairs.

    6つの手順を実行する。出力: 終わったあとに入っているものの件数。

    すでに取引が入っているデータベースには、もう一度取り込まない。取り込みのあとの手順（索引、利用者、
    outcome）は、足りないものだけを足す。だから、2回目の実行は、修復になる。
    """
    owner, app = owner_conninfo(settings), app_conninfo(settings)
    applied = migrate(owner, settings.app_db_user, settings.app_db_password.get_secret_value())
    logger.info("migrations applied now: %d", len(applied))
    if settings.metrics_db_password is not None:
        ensure_reader(
            owner, settings.metrics_db_user, settings.metrics_db_password.get_secret_value(), settings.app_now
        )
    with psycopg.connect(owner) as connection:
        stored = connection.execute("SELECT count(*) FROM transactions").fetchone()[0]

    # The dataset is fetched or generated either way: the simulated analysts need its labels.
    # データセットは、どちらの場合も用意する: 模擬のアナリストには、そのラベルが要る。
    folder = dataset(folder)

    if stored:
        logger.info("the database already holds %d transactions: not ingested again", stored)
    else:
        tokenizer = Tokenizer(settings.token_hmac_key.get_secret_value().encode())
        vault_key = base64.urlsafe_b64decode(settings.vault_enc_key.get_secret_value())
        broker = InMemoryBroker()
        # Names in free text are found with the same model as in an ordinary ingestion.
        # 自由な文章の中の氏名は、ふつうの取り込みと同じモデルで見つける。
        detector = PresidioDetector(DEFAULT_MODEL)
        with psycopg.connect(owner) as connection:
            for source in SOURCES:
                report = ingest_source(
                    connection, source, folder, tokenizer, vault_key, detector, broker.producer()
                )
                logger.info(
                    "ingested %-24s read %6d  inserted %6d  rejected %d",
                    source.name, report.read, report.inserted, report.rejected,
                )  # fmt: skip
            connection.commit()
        with psycopg.connect(app) as connection:
            state, _ = rebuild_state(connection)
            connection.rollback()
            worked = run(
                broker.consumer(TRANSACTIONS_TOPIC, GROUP),
                broker.producer(),
                connection,
                until_idle=0,
                poll_seconds=0,
                scorer=Scorer(LinearModel.load(), state),
                after_alerts=correlate,
            )
            logger.info(
                "scored: stored %d  alerts %d  dead letters %d",
                worked.stored,
                worked.alerts,
                worked.dead_letters,
            )

    with psycopg.connect(app) as connection:
        index, embedder = build(settings)
        logger.info("chunks: %s", sync_chunks(connection))
        connection.commit()
        logger.info("vectors: %s", sync_vectors(connection, index, embedder))
        connection.commit()
        logger.info("search: %s", status(connection, index))

        logger.info("demo users created: %d", seed_demo_users(connection))
        connection.commit()
        truth = fraud_transactions(folder / "labels" / "transactions_labels.csv")
        closed = simulate(connection, Access(app), truth, outcomes, now_for(settings))
        logger.info("simulated outcomes: %s", closed)
    with psycopg.connect(owner) as connection:
        for user_id, *_ in DEMO_USERS:
            set_password(connection, user_id, settings.demo_user_password.get_secret_value())
        connection.commit()
        counts = connection.execute(
            "SELECT (SELECT count(*) FROM transactions), (SELECT count(*) FROM alerts), "
            "(SELECT count(*) FROM cases WHERE status = 'open'), "
            "(SELECT count(*) FROM cases WHERE status = 'closed'), "
            "(SELECT count(*) FROM disputes), (SELECT count(*) FROM chunks), (SELECT count(*) FROM users)"
        ).fetchone()
    names = ("transactions", "alerts", "open_cases", "closed_cases", "disputes", "chunks", "users")
    return dict(zip(names, counts, strict=True))


def main() -> int:
    """Command-line entry point: seed and print the counts; 1 when a setting is missing.

    コマンドラインの入口: データを入れ、件数を表示する。設定が欠けていれば 1。
    """
    parser = argparse.ArgumentParser(description="Fill an empty deployment with the small synthetic dataset.")
    parser.add_argument(
        "--outcomes",
        type=int,
        default=int(os.environ.get("SEED_OUTCOMES", "150")),
        help="cases the simulated analysts close (default: SEED_OUTCOMES, or 150)",
    )
    args = parser.parse_args()
    install_log_redaction()
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    for noisy in ("presidio-analyzer", "pdfminer", "PIL", "httpx"):
        logging.getLogger(noisy).setLevel(logging.ERROR)
    settings = get_settings()
    missing = needed(settings)
    if missing:
        logger.error("not set: %s", ", ".join(missing))
        return 1
    with tempfile.TemporaryDirectory() as folder:
        found = seed(settings, args.outcomes, Path(folder))
    logger.info("done: %s", found)
    return 0


if __name__ == "__main__":
    sys.exit(main())
