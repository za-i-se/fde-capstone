"""The database foundation: migrations, the two roles, the vault table and idempotent writes.

データベースの土台: 表の変更の適用、2つの役割、保管庫の表、冪等な書き込み。
"""

from datetime import UTC, datetime
from decimal import Decimal

import psycopg
import pytest

from riskcopilot.db.migrate import MIGRATIONS, migrate
from riskcopilot.db.repository import store
from riskcopilot.db.vault_pg import MaskStore, PostgresVault
from riskcopilot.models import Dispute, Merchant, TransactionEvent
from riskcopilot.protection import Kind

VAULT_KEY = bytes(range(32))
DISPUTE = Dispute(
    dispute_id="CB-1",
    network="A",
    txn_id="T-0000001",
    reason_code="C20",
    amount=Decimal("120.50"),
    currency="INR",
    payment_method="card",
    instrument_token="PAN_aaaaaaaaaaaaaaaa",
    instrument_bin="422605",
    instrument_last4="1076",
    merchant_id="M-20025",
    received_at=datetime(2026, 11, 20, 6, 0, tzinfo=UTC),
    due_at=datetime(2026, 12, 4, 6, 0, tzinfo=UTC),
    status="open",
    due_at_as_received="2026-12-04T06:00:00Z",
)
TRANSACTION = TransactionEvent(
    txn_id="T-0000001",
    occurred_at=datetime(2026, 11, 12, 22, 42, tzinfo=UTC),
    amount=Decimal("17900.01"),
    currency="INR",
    payment_method="card",
    txn_type="payment",
    txn_kind="purchase",
    card_token="PAN_aaaaaaaaaaaaaaaa",
    card_bin="422605",
    card_last4="1076",
    customer_ref="CUST-12345678",
    merchant_id="M-20025",
    channel="batch",
)


def test_migrations_are_applied_once(database):
    """Every migration file is recorded, and running the migration again applies nothing.

    変更のファイルはすべて記録されていて、もう一度適用しても何も適用されない。
    """
    with psycopg.connect(database["owner"]) as conn:
        recorded = [row[0] for row in conn.execute("SELECT version FROM schema_migrations ORDER BY 1")]

    assert recorded == sorted(path.name for path in MIGRATIONS.glob("*.sql"))
    assert migrate(database["owner"], database["app_role"], database["app_password"]) == []


def test_no_table_has_a_column_for_a_clear_card_number(connection):
    """The schema itself has nowhere to put a full card number or a CVV (SCH-05, SEC-11).

    表の定義そのものに、カード番号の全桁や CVV を入れる場所がない（SCH-05、SEC-11）。
    """
    columns = [
        row[0]
        for row in connection.execute(
            "SELECT column_name FROM information_schema.columns WHERE table_schema IN ('public', 'vault')"
        )
    ]

    assert "card_token" in columns
    assert [name for name in columns if "cvv" in name or "expiry" in name or name.endswith("_number")] == []


def test_application_role_cannot_touch_the_vault(connection, app_connection):
    """The worker's and API's role reads protected tables, and the database refuses it the vault.

    ワーカーと API の役割は、保護した表を読める。保管庫については、データベースが拒否する。
    """
    vault = PostgresVault(connection, VAULT_KEY)
    vault.put("EML_aaaaaaaaaaaaaaaa", Kind.EMAIL, "vedant.doctor62542@mail.example")
    vault.flush()
    connection.commit()

    assert app_connection.execute("SELECT count(*) FROM disputes").fetchone() == (0,)
    with pytest.raises(psycopg.errors.InsufficientPrivilege):
        app_connection.execute("SELECT * FROM vault.entries")
    app_connection.rollback()
    with pytest.raises(psycopg.errors.InsufficientPrivilege):
        app_connection.execute("DELETE FROM vault.entries")
    app_connection.rollback()


def test_application_role_writes_transactions_and_nothing_else(app_connection):
    """The worker may insert transactions; it may not change disputes or the audit of ingestion.

    ワーカーは取引を挿入できる。異議や、取り込みの記録を書き換えることはできない。
    """
    assert store(app_connection, TRANSACTION) == "inserted"
    app_connection.rollback()
    for statement in (
        "INSERT INTO disputes (dispute_id) VALUES ('x')",
        "DELETE FROM ingestion_runs",
        "UPDATE transactions SET amount = 0",
    ):
        with pytest.raises(psycopg.errors.InsufficientPrivilege):
            app_connection.execute(statement)
        app_connection.rollback()


def test_vault_table_holds_ciphertext_that_only_the_key_opens(connection):
    """A value written to the vault table comes back with the key, and the stored bytes hide it.

    保管庫の表に書いた値は、鍵があれば取り出せる。保存されているバイト列からは読み取れない。
    """
    vault = PostgresVault(connection, VAULT_KEY)
    vault.put("NAM_aaaaaaaaaaaaaaaa", Kind.NAME, "Zephyrine Quillfeather")
    vault.put("NAM_aaaaaaaaaaaaaaaa", Kind.NAME, "Zephyrine Quillfeather")
    assert vault.flush() == 1
    stored = bytes(connection.execute("SELECT ciphertext FROM vault.entries").fetchone()[0])

    assert b"Zephyrine" not in stored
    assert PostgresVault(connection, VAULT_KEY).reveal("NAM_aaaaaaaaaaaaaaaa") == "Zephyrine Quillfeather"
    with pytest.raises(KeyError):
        vault.reveal("NAM_bbbbbbbbbbbbbbbb")
    with pytest.raises(ValueError, match="never stored"):
        vault.put("PAN_aaaaaaaaaaaaaaaa", Kind.PAN, "4226059266691076")


def test_vault_entries_of_a_rolled_back_transaction_are_not_kept(connection):
    """A vault entry is stored with the record it belongs to, or not at all.

    保管庫のエントリは、それが属するレコードと一緒に保存されるか、まったく保存されないかのどちらか。
    """
    vault = PostgresVault(connection, VAULT_KEY)
    vault.put("PHN_aaaaaaaaaaaaaaaa", Kind.PHONE, "+918946840087")
    vault.flush()
    connection.rollback()

    assert connection.execute("SELECT count(*) FROM vault.entries").fetchone() == (0,)


def test_masks_are_written_once_per_token(connection):
    """The mask of a token is stored once, however often the token is seen.

    トークンのマスクは、そのトークンを何回見ても、1回だけ保存される。
    """
    masks = MaskStore(connection)
    masks.add({"EML_aaaaaaaaaaaaaaaa": "v***@mail.example"})
    masks.add({"EML_aaaaaaaaaaaaaaaa": "v***@mail.example", "PAN_aaaaaaaaaaaaaaaa": "422605******1076"})
    assert masks.flush() == 2
    masks.add({"EML_aaaaaaaaaaaaaaaa": "v***@mail.example"})

    assert masks.flush() == 0
    assert connection.execute("SELECT kind, mask FROM token_masks ORDER BY token").fetchall() == [
        ("EML", "v***@mail.example"),
        ("PAN", "422605******1076"),
    ]


def test_storing_the_same_record_twice_keeps_one_row(connection):
    """The primary key makes a second write a no-op that is reported as a duplicate (NFR-17).

    主キーがあるので、2回目の書き込みは何もせず、「重複」として報告される（NFR-17）。
    """
    merchant = Merchant(merchant_id="M-20025", legal_name="Chaudhry Inc")

    assert store(connection, merchant) == "inserted"
    assert store(connection, merchant) == "duplicate"
    assert store(connection, DISPUTE) == "inserted"
    assert store(connection, DISPUTE) == "duplicate"
    assert connection.execute("SELECT count(*) FROM disputes").fetchone() == (1,)


def test_dispute_sent_again_with_a_new_status_is_updated_not_duplicated(connection):
    """When a network re-sends a dispute with another status, the one row is updated (POL-002).

    ネットワークが異議を別の状態で送り直してきたら、その1行を更新する（POL-002）。
    """
    store(connection, DISPUTE)
    answered = DISPUTE.model_copy(
        update={"status": "responded", "responded_at": datetime(2026, 11, 25, tzinfo=UTC)}
    )

    assert store(connection, answered) == "updated"
    assert connection.execute("SELECT status, count(*) OVER () FROM disputes").fetchone() == ("responded", 1)
