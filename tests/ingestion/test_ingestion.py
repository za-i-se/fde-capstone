"""Ingestion end to end, on the small dataset and a real PostgreSQL.

小さいデータセットと本物の PostgreSQL を使って、取り込みを最初から最後まで確かめる。
"""

import dataclasses
import json
import logging
import shutil

import pandas as pd
import pytest

from riskcopilot.ingestion.readers import JsonLinesReader
from riskcopilot.ingestion.runner import SOURCES, IngestionAborted, ingest_source
from riskcopilot.log_safety import install_log_redaction
from riskcopilot.protection import Tokenizer

TOKEN_KEY = b"test-token-key-0123456789abcdef-0123456789"
VAULT_KEY = bytes(range(32))
BY_NAME = {source.name: source for source in SOURCES}
# The sources that are written straight to the database. Transactions go through the stream and
# are tested in test_transactions.py.
# データベースに直接書くソース。取引はストリームを通るので、test_transactions.py で確かめる。
DATABASE_SOURCES = [source for source in SOURCES if source.sink == "database"]


def ingest(connection, data, names=None):
    """Ingest the named database sources (all by default) without a name model; reports by name.

    名前で指定した、データベースに書くソース（指定がなければ全部）を、氏名のモデルなしで取り込む。
    名前ごとの結果を返す。
    """
    tokenizer = Tokenizer(TOKEN_KEY)
    chosen = [source for source in DATABASE_SOURCES if names is None or source.name in names]
    return {s.name: ingest_source(connection, s, data, tokenizer, VAULT_KEY, None) for s in chosen}


def everything_stored(connection) -> str:
    """Every row of every table as text, with the vault's stored bytes appended as text.

    すべての表のすべての行を文字列にしたもの。保管庫に保存されたバイト列も、文字列にして足す。
    """
    tables = [
        row[0]
        for row in connection.execute(
            "SELECT table_schema || '.' || table_name FROM information_schema.tables "
            "WHERE table_schema IN ('public', 'vault')"
        )
    ]
    parts = []
    for table in tables:
        parts += [row[0] for row in connection.execute(f"SELECT t::text FROM {table} t")]  # noqa: S608
    stored = connection.execute("SELECT ciphertext FROM vault.entries").fetchall()
    parts += [bytes(row[0]).decode("latin-1") for row in stored]
    return "\n".join(parts)


@pytest.fixture
def redacting(monkeypatch):
    """Install the log safety net for one test and restore the normal record factory afterwards.

    テスト1つのあいだだけログの安全網を有効にし、終わったら元のレコードの作り方に戻す。
    """
    import riskcopilot.log_safety as log_safety

    original = logging.getLogRecordFactory()
    monkeypatch.setattr(log_safety, "_installed", False)
    install_log_redaction()
    yield
    logging.setLogRecordFactory(original)


@pytest.fixture
def canaries(out):
    """The planted values of the small dataset.

    小さいデータセットに仕込んだ値。
    """
    return json.loads((out / "canaries.json").read_text())


def test_every_source_arrives_with_the_counts_of_the_manifest(connection, out):
    """What is stored equals what the generator says it wrote (the re-sent rows count as duplicates).

    保存された件数が、生成器が書いたと言っている件数と合う（再送された行は重複として数える）。
    """
    counts = json.loads((out / "manifest.json").read_text())["counts"]
    reports = ingest(connection, out)

    def rows(table: str) -> int:
        """How many rows a table holds.

        表にある行の数。
        """
        return connection.execute(f"SELECT count(*) FROM {table}").fetchone()[0]  # noqa: S608

    assert rows("disputes") == counts["disputes"]
    assert rows("log_events") == counts["log_lines"]
    assert rows("documents") == counts["complaints"] + counts["evidence_files"] + counts["policies"]
    assert rows("merchants") == counts["merchants"]
    assert rows("reason_codes") == 14
    assert reports["chargebacks_network_a"].duplicates == (
        counts["disputes_network_a_csv_rows"] + counts["disputes_network_b_xml"] - counts["disputes"]
    )
    assert all(report.rejected == 0 for report in reports.values())
    assert rows("ingestion_runs") == len(DATABASE_SOURCES)
    assert connection.execute("SELECT DISTINCT status FROM ingestion_runs").fetchall() == [("completed",)]


def test_ingesting_the_same_files_again_adds_nothing(connection, out):
    """A second run finds every record by its ID: no new row, every record a duplicate (NFR-17).

    2回目の実行では、どのレコードも ID で見つかる: 行は増えず、すべてが重複になる（NFR-17）。
    """
    first = ingest(connection, out)
    before = everything_stored(connection).count("\n")
    second = ingest(connection, out)

    assert sum(report.inserted for report in second.values()) == 0
    assert all(second[name].duplicates == first[name].read for name in first)
    tables = "disputes, log_events, documents, merchants, reason_codes, token_masks, security_events"
    for table in tables.split(", "):
        count = connection.execute(f"SELECT count(*) FROM {table}").fetchone()[0]  # noqa: S608
        assert count > 0
    assert everything_stored(connection).count("\n") == before + len(DATABASE_SOURCES)


def test_nothing_planted_is_in_the_database_or_the_logs(connection, out, canaries, redacting, caplog):
    """After ingesting everything, no planted value is in any table, in the vault's bytes or in a log line.

    This is the sink check for the database and the logs (LEAK-03, LEAK-04).

    すべてを取り込んだあと、仕込んだ値は、どの表にも、保管庫のバイト列にも、ログの行にもない。

    データベースとログという出口の検査（LEAK-03、LEAK-04）。
    """
    caplog.set_level(logging.DEBUG)
    ingest(connection, out)
    stored = everything_stored(connection)
    logged = "\n".join(logging.Formatter().format(record) for record in caplog.records)

    assert len(canaries) > 50
    assert [c["value"] for c in canaries if c["value"] in stored] == []
    assert [c["value"] for c in canaries if c["value"] in logged] == []


def test_disputes_of_both_networks_share_one_shape(connection, out):
    """Rows from network A and B have UTC times, rupee amounts and the four statuses.

    ネットワーク A と B の行は、どちらも UTC の時刻、ルピーの金額、4つの状態を持つ。
    """
    ingest(connection, out, {"chargebacks_network_a", "chargebacks_network_b"})
    xml_amounts = dict(
        connection.execute("SELECT dispute_id, amount FROM disputes WHERE network = 'B'").fetchall()
    )
    networks = connection.execute("SELECT network, count(*) FROM disputes GROUP BY 1 ORDER BY 1").fetchall()
    statuses = {row[0] for row in connection.execute("SELECT DISTINCT status FROM disputes")}
    late = connection.execute("SELECT count(*) FROM disputes WHERE due_at <= received_at").fetchone()[0]
    raw = (out / "chargebacks_network_b.xml").read_text()
    some_id, some_amount = next(iter(xml_amounts.items()))
    minor = int(raw.split(f"<CaseId>{some_id}</CaseId>")[1].split('minorUnits="')[1].split('"')[0])

    assert [n for n, _ in networks] == ["A", "B"]
    assert statuses <= {"open", "responded", "won", "lost"}
    assert late == 0
    assert some_amount * 100 == minor


def test_secrets_found_in_text_become_events_without_the_secret(connection, out, canaries):
    """A secret in a log message is removed and leaves a security event that names the record only.

    ログのメッセージの中のシークレットは取り除かれ、どのレコードかだけを示すセキュリティイベントが残る。
    """
    ingest(connection, out, {"device_gateway_logs"})
    events = connection.execute("SELECT kind, detail, record_ref, field_name FROM security_events").fetchall()
    counts = connection.execute("SELECT event_counts FROM ingestion_runs").fetchone()[0]
    messages = [
        row[0] for row in connection.execute("SELECT message FROM log_events WHERE event = 'gateway_error'")
    ]

    assert {kind for kind, *_ in events} == {"secret_removed", "card_number_in_text"}
    assert all(ref.startswith("E-") and field == "message" for _, _, ref, field in events)
    assert {detail for kind, detail, *_ in events if kind == "secret_removed"} <= {
        "api_key",
        "password",
        "bearer_token",
    }
    assert counts["secret_removed"] + counts["card_number_in_text"] == len(events)
    assert all("removed]" in message or "PAN_" in message for message in messages)


def test_broken_record_is_rejected_and_the_rest_is_ingested(
    connection, out, tmp_path, canaries, redacting, caplog
):
    """One bad line does not stop the file; what is kept about it is its position and the kind of error.

    The bad lines carry a planted name and email, which must appear nowhere afterwards.

    壊れた行が1つあっても、ファイルは止まらない。その行について残すのは、位置とエラーの種類だけ。

    壊れた行には仕込んだ氏名とメールを入れてあり、あとでどこにも現れてはならない。
    """
    name = next(c["value"] for c in canaries if c["type"] == "name")
    address = next(c["value"] for c in canaries if c["type"] == "email")
    data = tmp_path / "data"
    shutil.copytree(out, data)
    logs = (data / "device_gateway_logs.jsonl").read_text().splitlines()
    logs.insert(3, '{"event_id": "E-broken", "username": "' + address + '", "ts": "2026-11-01T00')
    (data / "device_gateway_logs.jsonl").write_text("\n".join(logs) + "\n")
    disputes = pd.read_csv(data / "chargebacks_network_a.csv", dtype=str, keep_default_na=False)
    disputes.loc[1, ["account_holder_name", "due_at"]] = [name, "next Tuesday"]
    disputes.to_csv(data / "chargebacks_network_a.csv", index=False)
    caplog.set_level(logging.DEBUG)

    reports = ingest(connection, data, {"device_gateway_logs", "chargebacks_network_a"})
    rejected = connection.execute(
        "SELECT r.source, x.position, x.error_kind FROM rejected_records x "
        "JOIN ingestion_runs r USING (run_id) ORDER BY 1"
    ).fetchall()
    stored = everything_stored(connection)
    logged = "\n".join(logging.Formatter().format(record) for record in caplog.records)

    assert rejected == [
        ("chargebacks_network_a", 3, "ValueError"),
        ("device_gateway_logs", 4, "JSONDecodeError"),
    ]
    assert reports["device_gateway_logs"].inserted == len(logs) - 1
    assert reports["chargebacks_network_a"].rejected == 1
    for value in (name, address, "next Tuesday"):
        assert value not in stored
        assert value not in logged


def test_field_without_a_rule_stops_the_file_and_keeps_none_of_it(connection, out, tmp_path, canaries):
    """A new column is not ingested unprotected: the file stops, nothing of it is stored, the run fails.

    新しい列が、保護されないまま取り込まれることはない: ファイルは止まり、何も保存されず、実行は失敗になる。
    """
    name = next(c["value"] for c in canaries if c["type"] == "name")
    data = tmp_path / "data"
    shutil.copytree(out, data)
    disputes = pd.read_csv(data / "chargebacks_network_a.csv", dtype=str, keep_default_na=False)
    disputes["mother_maiden_name"] = ""
    disputes.loc[5, "mother_maiden_name"] = name
    disputes.to_csv(data / "chargebacks_network_a.csv", index=False)

    with pytest.raises(IngestionAborted) as raised:
        ingest(connection, data, {"chargebacks_network_a"})
    run = connection.execute("SELECT status, failure, inserted FROM ingestion_runs").fetchone()

    assert "mother_maiden_name" in str(raised.value)
    assert name not in str(raised.value)
    assert raised.value.__context__ is None or name not in str(raised.value.__context__)
    assert connection.execute("SELECT count(*) FROM disputes").fetchone() == (0,)
    assert connection.execute("SELECT count(*) FROM vault.entries").fetchone() == (0,)
    assert (run[0], run[2]) == ("failed", 0)
    assert name not in run[1]


def test_file_that_cannot_be_parsed_stops_without_quoting_it(connection, out, tmp_path, canaries):
    """A broken XML file fails as a whole; the failure names the kind of error and the file only.

    壊れた XML ファイルは、全体として失敗する。失敗の記録には、エラーの種類とファイル名だけが入る。
    """
    name = next(c["value"] for c in canaries if c["type"] == "name")
    data = tmp_path / "data"
    shutil.copytree(out, data)
    (data / "chargebacks_network_b.xml").write_text(f"<ChargebackFile><Chargeback><AccountHolder>{name}")

    with pytest.raises(IngestionAborted) as raised:
        ingest(connection, data, {"chargebacks_network_b"})

    assert str(raised.value) == "ParseError while reading chargebacks_network_b.xml"
    assert connection.execute("SELECT status, failure FROM ingestion_runs").fetchone() == (
        "failed",
        "ParseError while reading chargebacks_network_b.xml",
    )


class NoisyReader(JsonLinesReader):
    """A reader that remembers the clear name of every record it parses, for the test to use.

    解析したレコードの平文の氏名を覚えておく読み取りの部品。テストで使う。
    """

    def __init__(self) -> None:
        """Start with nothing seen.

        何も見ていない状態で始める。
        """
        self.seen: list[str] = []

    def parse(self, item: str) -> dict:
        """Parse as usual and remember the sender's name.

        いつもどおり解析し、差出人の氏名を覚えておく。
        """
        record = super().parse(item)
        self.seen.append(record["customer"]["name"])
        return record


def test_name_does_not_leak_when_code_inside_the_zone_logs_and_fails(
    connection, out, canaries, redacting, caplog
):
    """Worst case: the mapping step logs the clear name of the record and then fails quoting it.

    The planted name is in neither the log, the error kept in the database, nor any table.

    最悪の場合: 詰め替えの段が、レコードの平文の氏名をログに書き、それを引用して失敗する。

    仕込んだ氏名は、ログにも、データベースに残したエラーにも、どの表にもない。
    """
    names = [c["value"] for c in canaries if c["type"] == "name"]
    reader = NoisyReader()

    def failing_model(fields):
        """Log the clear name and fail with an error that quotes it.

        平文の氏名をログに書き、それを引用したエラーで失敗する。
        """
        logging.getLogger("careless.library").warning("mapping record of %s", reader.seen[-1])
        raise RuntimeError(f"cannot map the complaint of {reader.seen[-1]}")

    source = dataclasses.replace(BY_NAME["complaints_text"], reader=reader, to_model=failing_model)
    caplog.set_level(logging.DEBUG)

    report = ingest_source(connection, source, out, Tokenizer(TOKEN_KEY), VAULT_KEY, None)
    logged = "\n".join(logging.Formatter().format(record) for record in caplog.records)
    kinds = {row[0] for row in connection.execute("SELECT error_kind FROM rejected_records")}

    assert set(names) <= set(reader.seen)
    assert report.rejected == report.read > 0
    assert kinds == {"RuntimeError"}
    assert "mapping record of [value redacted]" in logged
    assert [name for name in names if name in logged] == []
    assert [name for name in names if name in everything_stored(connection)] == []
