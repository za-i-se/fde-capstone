"""The dispute files and the device and gateway logs of the small dataset.

小さいデータセットの、異議のファイルと、端末・ゲートウェイのログを確かめる。
"""

import json
from xml.etree import ElementTree as ET

import pandas as pd
import pytest

from datagen.config import GenConfig
from datagen.disputes import XML_STATE

CFG = GenConfig.small()
NOW = pd.Timestamp(CFG.demo_now)


@pytest.fixture(scope="module")
def csv_rows(out):
    """Network A's CSV exactly as written, including the rows the network sent twice.

    ネットワーク A の CSV を書かれたとおりに読む。ネットワークが2回送った行も含む。
    """
    return pd.read_csv(out / "chargebacks_network_a.csv", dtype=str, keep_default_na=False)


@pytest.fixture(scope="module")
def xml_cases(out):
    """Network B's XML as a list of <Chargeback> elements.

    The file was written by our own generator a moment ago, so parsing it here is safe.

    ネットワーク B の XML を、<Chargeback> 要素のリストとして読む。

    このファイルは直前に自分たちの生成器が書いたものなので、ここで解析しても安全。
    """
    return list(ET.parse(out / "chargebacks_network_b.xml").getroot())  # noqa: S314


@pytest.fixture(scope="module")
def disputes(csv_rows, xml_cases):
    """Both network files brought to one shape, the way ingestion will have to do it.

    Out: one row per dispute with dispute_id, txn_id, status, and received / due as UTC times.

    2社のファイルを、取り込みがやることになるのと同じように、1つの形にそろえる。

    出力: 異議1件につき1行。dispute_id、txn_id、status と、UTC にした received / due。
    """
    state_to_status = {state: status for status, state in XML_STATE.items()}
    from_xml = pd.DataFrame(
        {
            "dispute_id": case.findtext("CaseId"),
            "txn_id": case.findtext("AcquirerReference"),
            "status": state_to_status[case.findtext("State")],
            "received_at": case.findtext("Received"),
            "due_at": case.findtext("RespondBy"),
        }
        for case in xml_cases
    )
    both = pd.concat([csv_rows.drop_duplicates()[from_xml.columns], from_xml], ignore_index=True)
    both["received"] = pd.to_datetime(both["received_at"], utc=True)
    both["due"] = pd.to_datetime(both["due_at"], utc=True)
    return both


@pytest.fixture(scope="module")
def log_events(out):
    """The log file as a list of JSON events.

    ログのファイルを、JSON イベントのリストとして読む。
    """
    return [json.loads(line) for line in (out / "device_gateway_logs.jsonl").read_text().splitlines()]


def test_dispute_counts_match_the_configuration(csv_rows, xml_cases, disputes):
    """The configured number of disputes exists, split between the two networks, each with its own ID.

    設定した件数の異議があり、2社に分かれていて、ID はすべて違う。
    """
    assert len(disputes) == CFG.n_disputes
    assert disputes["dispute_id"].is_unique
    assert len(xml_cases) == CFG.n_disputes_xml
    assert csv_rows["dispute_id"].nunique() == CFG.n_disputes - CFG.n_disputes_xml


def test_network_a_file_repeats_some_rows(csv_rows):
    """The CSV contains exactly the configured number of re-sent rows (idempotent ingestion is needed).

    CSV には、設定した件数ちょうどの再送された行が入っている（取り込みは冪等でなければならない）。
    """
    assert csv_rows.duplicated().sum() == CFG.n_dispute_duplicate_rows


def test_every_dispute_is_about_an_earlier_purchase(disputes, batch, stream):
    """Each dispute points to its own purchase, arrives after it, and is due after it arrives.

    どの異議も、それぞれ別の購入を指し、その購入よりあとに届き、届いたあとに期限が来る。
    """
    times = dict(zip(batch["txn_id"], batch["timestamp"], strict=True))
    times.update({e["event_id"]: e["occurred_at"] for e in stream})
    kinds = dict(zip(batch["txn_id"], batch["txn_kind"], strict=True))
    kinds.update({e["event_id"]: e["kind"] for e in stream})

    assert disputes["txn_id"].is_unique
    assert (disputes["txn_id"].map(kinds) == "purchase").all()
    assert (pd.to_datetime(disputes["txn_id"].map(times), utc=True) < disputes["received"]).all()
    assert (disputes["received"] < disputes["due"]).all()
    assert (disputes["received"] <= NOW).all()


def test_sample_query_four_has_a_known_answer(disputes):
    """Open disputes due within 48 hours of `demo_now`, and overdue ones, match the configured counts.

    `demo_now` から 48 時間以内に期限が来る open の異議と、期限を過ぎた open の異議が、
    設定した件数と一致する。
    """
    open_disputes = disputes[disputes["status"] == "open"]
    due_soon = (open_disputes["due"] >= NOW) & (open_disputes["due"] <= NOW + pd.Timedelta(hours=48))

    assert len(open_disputes) == round(CFG.n_disputes * CFG.dispute_open_share)
    assert due_soon.sum() == CFG.n_disputes_due_48h
    assert (open_disputes["due"] < NOW).sum() == CFG.n_disputes_overdue


def test_showcase_dispute_fits_sample_query_two(out, csv_rows):
    """CB-77812 is in the CSV: goods not received, open, with its deadline still ahead.

    CB-77812 が CSV にある: 商品が届いていない、open、期限はまだ先。
    """
    showcase = csv_rows[csv_rows["dispute_id"] == CFG.showcase_dispute].iloc[0]
    codes = pd.read_csv(out / "reference" / "reason_codes.csv", dtype=str)
    category = codes[(codes["network"] == "A") & (codes["reason_code"] == showcase["reason_code"])][
        "category"
    ]

    assert category.item() == "goods_not_received"
    assert showcase["status"] == "open"
    assert showcase["payment_method"] == "card"
    assert pd.Timestamp(showcase["due_at"]) > NOW + pd.Timedelta(hours=48)


def test_network_b_file_has_its_own_shape(xml_cases):
    """The XML uses India time and amounts in paise, so ingestion must convert both.

    XML はインド時間とパイサ単位の金額を使う。取り込みで両方を変換する必要がある。
    """
    case = xml_cases[0]

    assert case.findtext("Received").endswith("+05:30")
    assert case.find("Amount").get("minorUnits").isdigit()
    assert case.findtext("State") in XML_STATE.values()


def test_network_files_carry_no_ground_truth(out, csv_rows):
    """The answers live only in labels/: the network files have no category or fraud column.

    答えは labels/ にだけある。ネットワークのファイルには、種類や不正の列がない。
    """
    label_columns = set(pd.read_csv(out / "labels" / "disputes_labels.csv").columns) - {
        "dispute_id",
        "network",
    }

    assert label_columns.isdisjoint(csv_rows.columns)
    assert "gt_" not in (out / "chargebacks_network_b.xml").read_text()


def test_log_file_has_the_configured_lines_in_time_order(log_events):
    """Exactly the configured number of lines, with unique IDs, sorted by time, system logs included.

    行数は設定どおりちょうどで、ID は重複せず、時刻順に並び、システムログも入っている。
    """
    timestamps = [e["ts"] for e in log_events]

    assert len(log_events) == CFG.n_log_lines
    assert len({e["event_id"] for e in log_events}) == CFG.n_log_lines
    assert timestamps == sorted(timestamps)
    assert sum(e["source"] == "syslog" for e in log_events) == CFG.n_system_log_lines
    assert {e["source"] for e in log_events} == {"device-sdk", "gateway", "syslog"}


def test_card_testing_ring_leaves_declines_in_the_last_half_hour(out, log_events):
    """R2's declined attempts are all in the last 30 minutes and use the ring's adjacent BINs.

    R2 の拒否された試行はすべて最後の 30 分にあり、グループの隣り合った BIN を使っている。
    """
    labels = pd.read_csv(out / "labels" / "log_events_labels.csv", dtype=str, keep_default_na=False)
    ring_ids = set(labels.loc[labels["gt_ring_id"] == "R2", "event_id"])
    declines = [e for e in log_events if e["event_id"] in ring_ids and e["event"] == "payment_declined"]

    assert len(declines) >= 50
    assert all(pd.Timestamp(e["ts"]) >= NOW - pd.Timedelta(minutes=30) for e in declines)
    assert {e["card"]["bin"] for e in declines} <= {"459910", "459911", "459912"}


def test_planted_secrets_are_in_the_log_and_listed_as_canaries(out, log_events):
    """Every planted secret is really in the log file, and canaries.json says so.

    仕込んだシークレットはすべて実際にログのファイルにあり、canaries.json にもそう書かれている。
    """
    canaries = pd.DataFrame(json.loads((out / "canaries.json").read_text()))
    # Secrets of the same types are also planted in merchant emails; those belong to the complaint tests.
    # 同じ種類のシークレットは加盟店のメールにも仕込んである。そちらは苦情のテストで確かめる。
    is_secret = canaries["type"].str.startswith("secret_") | (canaries["type"] == "pan_in_log")
    secrets = canaries[is_secret & canaries["planted_in"].map(lambda f: "device_gateway_logs.jsonl" in f)]
    messages = " ".join(e.get("message", "") for e in log_events)

    assert len(secrets) == CFG.n_planted_log_secrets
    assert secrets["planted_in"].map(lambda files: files == ["device_gateway_logs.jsonl"]).all()
    assert all(value in messages for value in secrets["value"])


def test_canary_customers_also_appear_in_disputes_and_logs(out):
    """Canary values reach the network files and the log, so leak tests cover those sources too.

    機密値はネットワークのファイルとログにも入っている。漏えいテストがそのソースも対象にできる。
    """
    canaries = json.loads((out / "canaries.json").read_text())
    files = {name for canary in canaries for name in canary["planted_in"]}

    assert "device_gateway_logs.jsonl" in files
    assert files & {"chargebacks_network_a.csv", "chargebacks_network_b.xml"}
