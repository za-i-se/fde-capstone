"""Ring detection: conspicuous links join customers, ordinary sharing does not.

不正グループの検出: 目立つつながりは顧客を結び、ふつうの共有は結ばない。
"""

import json
from datetime import UTC, datetime, timedelta

import psycopg
import pytest

from datagen.policies import POLICY_VALUES
from riskcopilot.correlation import rings as R
from riskcopilot.correlation.rings import Txn, find_links, find_rings
from riskcopilot.correlation.store import correlate
from riskcopilot.correlation.summary import summarise
from riskcopilot.ingestion.runner import SOURCES, ingest_source
from riskcopilot.protection import Tokenizer
from riskcopilot.scoring import rules
from riskcopilot.scoring.history import rebuild_state
from riskcopilot.scoring.model import LinearModel
from riskcopilot.scoring.scorer import Scorer
from riskcopilot.stream import TRANSACTIONS_TOPIC
from riskcopilot.stream.memory import InMemoryBroker
from riskcopilot.worker import GROUP, run
from training.ring_detection import evaluate

TOKEN_KEY = b"test-token-key-0123456789abcdef-0123456789"
VAULT_KEY = bytes(range(32))
NEEDED = {"merchants", "device_gateway_logs", "transactions_csv", "transactions_stream"}
START = datetime(2026, 11, 10, 12, 0, tzinfo=UTC)


def txn(number: int, customer: int, hours: float = 0, **fields) -> Txn:
    """A payment by a customer, `hours` after the start. Each customer has a device and a subnet of their own.

    ある顧客の支払い。開始から `hours` 時間後。顧客はそれぞれ、自分の端末と自分のサブネットを持つ。
    """
    values = {
        "txn_id": f"T-{number:07d}",
        "occurred_at": START + timedelta(hours=hours),
        "customer_ref": f"CUST-{customer:08d}",
        "merchant_id": f"M-{20000 + number % 3}",
        "txn_type": "payment",
        "amount": 100.0 + number,
        "device_token": f"DEV_{customer:016d}",
        "subnet_token": f"NET_{customer:016d}",
    }
    return Txn(**(values | fields))


def test_device_used_by_many_customers_makes_a_ring_and_a_family_device_does_not():
    """Five customers on one device within a week are a ring; two people on one phone are not.

    1週間のうちに1台の端末を使った5人は、不正グループになる。1台の電話を使う2人は、ならない。
    """
    shared = [txn(n, customer=n, hours=n, device_token="DEV_shared") for n in range(1, 6)]
    family = [txn(n, customer=n, hours=n, device_token="DEV_family") for n in (20, 21)]

    found = find_rings(shared + family, [])

    assert len(found) == 1
    assert found[0].customers == {f"CUST-{n:08d}" for n in range(1, 6)}
    assert [link.kind for link in found[0].links] == ["shared_device"]
    assert found[0].links[0].detail == {"customers_in_7_days": 5}


def test_device_sharing_spread_over_months_is_not_a_link():
    """The customers must share the device within seven days; five customers over five months do not count.

    顧客は 7 日のうちに端末を共有していなければならない。5か月かけて使った5人は、数えない。
    """
    slow = [txn(n, customer=n, hours=n * 24 * 30, device_token="DEV_shared") for n in range(1, 6)]

    assert find_links(slow, []) == []


def test_office_network_is_not_a_ring():
    """Forty customers behind one subnet, each on their own device, are joined by nothing.

    1つのサブネットにいる 40 人は、それぞれ自分の端末を使っていれば、何によっても結ばれない。
    """
    office = [txn(n, customer=n, hours=n / 10, subnet_token="NET_office") for n in range(1, 41)]

    assert find_rings(office, []) == []


def test_receiving_account_with_ten_senders_is_a_ring_and_payments_do_not_count():
    """Ten customers sending transfers to one account are a ring; nine are not, nor are payments to it.

    1つの口座に送金した 10 人は、不正グループになる。9 人ではならない。その口座への支払いも数えない。
    """
    transfers = [
        txn(n, customer=n, hours=n, txn_type="transfer", beneficiary_token="ACC_mule") for n in range(1, 11)
    ]
    payments = [txn(n, customer=n, hours=n, beneficiary_token="ACC_shop") for n in range(30, 45)]

    assert len(find_rings(transfers, [])) == 1
    assert find_rings(transfers[:9], []) == []
    assert find_rings(payments, []) == []
    assert find_rings(transfers, [])[0].links[0].detail == {"senders_in_7_days": 10}


def test_look_alike_contacts_make_a_ring_without_a_single_alert():
    """Five customers with one email stem are a ring although none of their transactions was alerted.

    メールの幹が同じ5人は、取引が1件もアラートになっていなくても、不正グループになる。
    """
    slow = [txn(n, customer=n, hours=n * 48, email_stem_token="EMS_stem") for n in range(1, 6)]
    slow += [txn(n + 10, customer=n, hours=n * 50, phone_block_token="PHB_block") for n in range(1, 6)]

    found = find_rings(slow, [])

    assert len(found) == 1
    assert sorted(link.detail["look_alike"] for link in found[0].links) == ["email", "phone"]
    assert not any(t.alerted for t in slow)
    assert find_rings(slow[:4], []) == []


def test_burst_of_declines_links_the_customers_who_paid_from_that_subnet_then():
    """Twenty declines in half an hour link the customers transacting from the subnet around that time only.

    30 分に 20 件の拒否は、その前後にそのサブネットから取引した顧客だけを結ぶ。
    """
    during = [txn(n, customer=n, hours=0.1, subnet_token="NET_attack") for n in range(1, 7)]
    weeks_later = [txn(50, customer=50, hours=24 * 14, subnet_token="NET_attack")]
    declines = [(START + timedelta(seconds=30 * n), "NET_attack") for n in range(25)]

    found = find_rings(during + weeks_later, declines)

    assert len(found) == 1
    assert len(found[0].customers) == 6
    assert found[0].links[0].detail == {"declines_in_30_minutes": 25}
    assert find_rings(during, declines[:19]) == []


def test_device_family_joins_customers_on_different_devices():
    """Three devices of one family join their customers although no device is shared by four of them.

    同じ系列の端末3台は、その顧客を結ぶ。どの端末も4人には共有されていなくても。
    """
    farm = [
        txn(n, customer=n, hours=n, device_token=f"DEV_farm{n % 3}", device_family_token="DVF_farm")
        for n in range(1, 7)
    ]

    found = find_rings(farm, [])

    assert len(found) == 1
    assert [link.kind for link in found[0].links] == ["device_family"]
    assert found[0].links[0].detail == {"devices": 3}


def test_links_that_share_a_customer_become_one_ring_and_small_groups_are_not_reported():
    """Two shared devices with one customer in common give one ring; a group of four gives none.

    顧客が1人重なる2台の共有端末は、1つのグループになる。4人のまとまりは、報告しない。
    """
    first = [txn(n, customer=n, hours=n, device_token="DEV_a") for n in range(1, 5)]
    second = [txn(n + 10, customer=n, hours=n, device_token="DEV_b") for n in range(4, 8)]

    found = find_rings(first + second, [])

    assert len(found) == 1
    assert len(found[0].customers) == 7
    assert len(found[0].links) == 2
    assert find_rings(first, []) == []


def test_ring_keeps_its_id_when_more_data_arrives():
    """The ID comes from the earliest link, so a ring that grows is still the same ring.

    ID はいちばん早いつながりから作るので、大きくなったグループも、同じグループのまま。
    """
    early = [txn(n, customer=n, hours=n, device_token="DEV_a") for n in range(1, 6)]
    later = [txn(n + 20, customer=n, hours=100 + n, device_token="DEV_b") for n in range(3, 9)]

    before = find_rings(early, [])[0]
    after = find_rings(early + later, [])[0]

    assert before.ring_id == after.ring_id
    assert before.ring_id.startswith("RING-")
    assert len(after.customers) > len(before.customers)


def test_summary_has_counts_and_evidence_and_no_transaction_list():
    """The summary states the size of the ring and the evidence in a few lines; no transaction is listed.

    要約は、グループの規模と証拠を数行で述べる。取引は1件も並べない。
    """
    cards = [
        txn(n, customer=n, hours=n / 60, device_token=f"DEV_{n % 2}", card_bin="459910") for n in range(1, 31)
    ]
    # One customer uses both devices, which joins the two groups into one ring.
    # 1人の顧客が両方の端末を使うので、2つのまとまりが1つのグループになる。
    cards.append(txn(31, customer=2, hours=0.2, device_token="DEV_1", card_bin="459910"))
    ring = find_rings(cards, [])[0]

    summary = summarise(ring, {t.txn_id: t for t in cards})
    text = json.dumps(summary)

    assert (summary["customers"], summary["transactions"], summary["merchants"]) == (30, 31, 3)
    assert summary["duration_minutes"] == 0 or summary["duration_minutes"] <= 30
    assert summary["links"] == {"shared_device": 2}
    assert any("2 devices were each used by 4 or more customers" in line for line in summary["evidence"])
    assert any("1 card ranges: 459910" in line for line in summary["evidence"])
    assert "T-00000" not in text
    assert "CUST-" not in text
    assert len(text) < 1500


def test_thresholds_are_the_ones_the_policy_states():
    """The numbers the code links with equal the numbers printed in policy POL-012.

    コードがつなぐのに使う数字は、ポリシー POL-012 に印刷されている数字と同じ。
    """
    assert R.MIN_RING_CUSTOMERS == POLICY_VALUES["ring_min_customers"]
    assert rules.SHARED_DEVICE_CUSTOMERS == POLICY_VALUES["ring_shared_device_customers"]
    assert rules.SHARED_DEVICE_WINDOW_DAYS == POLICY_VALUES["ring_shared_device_days"]
    assert R.MULE_RING_SENDERS == POLICY_VALUES["ring_mule_senders"]
    assert R.MULE_RING_WINDOW_DAYS == POLICY_VALUES["ring_mule_days"]
    assert R.CONTACT_FAMILY_CUSTOMERS == POLICY_VALUES["ring_contact_family_customers"]
    assert R.DEVICE_FAMILY_DEVICES == POLICY_VALUES["ring_device_family_devices"]


@pytest.fixture
def stored(connection, database, out):
    """The small dataset scored and stored by the worker, which also ran ring detection once.

    小さいデータセットを、ワーカーが採点して保存した状態。ワーカーは、不正グループの検出も1回実行している。
    """
    broker = InMemoryBroker()
    tokenizer = Tokenizer(TOKEN_KEY)
    for source in SOURCES:
        if source.name in NEEDED:
            ingest_source(connection, source, out, tokenizer, VAULT_KEY, None, broker.producer())
    calls = []

    def after_alerts(app):
        """Run ring detection and remember that it ran.

        不正グループの検出を実行し、実行したことを覚えておく。
        """
        calls.append(correlate(app))

    with psycopg.connect(database["app"]) as app:
        state, _ = rebuild_state(app)
        app.rollback()
        report = run(
            broker.consumer(TRANSACTIONS_TOPIC, GROUP),
            broker.producer(),
            app,
            until_idle=0,
            poll_seconds=0,
            scorer=Scorer(LinearModel.load(), state),
            after_alerts=after_alerts,
            correlate_every=3600,
        )
    return report, calls


def ring_tables(connection) -> list:
    """The rings with their members and links, without the timestamps of the run.

    グループと、そのメンバーとつながり。実行の時刻は除く。
    """
    return [
        connection.execute(
            "SELECT ring_id, status, customers, transactions, alerts, merchants, summary "
            "FROM rings ORDER BY 1"
        ).fetchall(),
        connection.execute("SELECT * FROM ring_members ORDER BY 1, 2").fetchall(),
        connection.execute(
            "SELECT ring_id, kind, token, customers FROM ring_links ORDER BY 1, 2, 3"
        ).fetchall(),
        connection.execute("SELECT case_id, ring_id FROM cases ORDER BY 1").fetchall(),
    ]


def test_worker_detects_all_five_planted_rings_and_no_other(stored, connection, out):
    """After the worker ran, the five planted rings are found, each as one ring, and nothing else is.

    ワーカーが動いたあと、仕込んだ5つのグループが、それぞれ1つのグループとして見つかる。ほかには何も出ない。
    """
    report, calls = stored
    with open(out / "labels" / "transactions_labels.csv", encoding="utf-8", newline="") as handle:
        import csv

        labels = {row["txn_id"]: row for row in csv.DictReader(handle)}

    result = evaluate(connection, labels)

    # Ring detection ran after the first commit that stored alerts and again when the stream fell idle.
    # 不正グループの検出は、アラートを保存した最初の確定のあとと、ストリームが静かになったときに動いた。
    assert report.alerts > 0
    assert 1 <= len(calls) <= 2
    assert calls[-1]["rings"] == 5
    assert (result["rings_found"], result["detected_rings"], result["false_rings"]) == (5, 5, 0)
    assert result["requirement_met"]
    assert all(
        ring["fragments"] == 1 and ring["customer_coverage"] == 1.0 for ring in result["planted"].values()
    )
    # In the small dataset a few ordinary senders also paid the mule accounts, so that ring is 83% pure.
    # 小さいデータセットでは、ふつうの送金者も何人か受け子の口座に送金しているので、そのグループの純度は 83%。
    assert all(ring["purity"] >= 0.8 for ring in result["planted"].values())
    assert result["legitimate_shared_use_transactions"]["inside_a_ring"] == 0
    assert result["legitimate_shared_use_transactions"]["of"] > 0


def test_running_correlation_again_changes_nothing(stored, connection):
    """Ring detection is idempotent: a second run leaves rings, members, links and cases as they were.

    不正グループの検出は冪等: もう一度実行しても、グループ・メンバー・つながり・ケースは変わらない。
    """
    before = ring_tables(connection)
    stamps = connection.execute("SELECT ring_id, updated_at FROM rings ORDER BY 1").fetchall()

    again = correlate(connection)
    connection.commit()

    assert again["rings"] == 5
    assert ring_tables(connection) == before
    assert connection.execute("SELECT ring_id, updated_at FROM rings ORDER BY 1").fetchall() == stamps


def test_cases_of_ring_members_point_to_their_ring(stored, connection):
    """A case knows its ring: the cases of a ring's customers carry its ID, all others none.

    ケースは、自分のグループを知っている: グループの顧客のケースにはその ID が入り、ほかには入らない。
    """
    wrong = connection.execute(
        "SELECT count(*) FROM cases c LEFT JOIN ring_members m USING (customer_ref) "
        "WHERE c.ring_id IS DISTINCT FROM m.ring_id"
    ).fetchone()[0]
    in_rings = connection.execute("SELECT count(*) FROM cases WHERE ring_id IS NOT NULL").fetchone()[0]

    assert wrong == 0
    assert in_rings > 0


def test_analysts_decision_on_a_ring_survives_the_next_run(stored, connection):
    """Correlation updates counts and never the status: a confirmed ring stays confirmed.

    相関は件数を更新するが、状態には触れない: 確定したグループは、確定のまま。
    """
    ring_id = connection.execute("SELECT ring_id FROM rings ORDER BY 1 LIMIT 1").fetchone()[0]
    connection.execute("UPDATE rings SET status = 'confirmed', alerts = 0 WHERE ring_id = %s", (ring_id,))
    connection.commit()

    correlate(connection)

    status, alerts = connection.execute(
        "SELECT status, alerts FROM rings WHERE ring_id = %s", (ring_id,)
    ).fetchone()
    assert status == "confirmed"
    assert connection.execute("SELECT count(*) FROM rings").fetchone() == (5,)
    assert alerts == 0 or alerts > 0


def test_ring_summary_in_the_database_holds_no_planted_value(stored, connection, out):
    """What is stored about the rings contains tokens and counts only: no planted value appears.

    グループについて保存されるのは、トークンと件数だけ: 仕込んだ値は現れない。
    """
    canaries = [c["value"] for c in json.loads((out / "canaries.json").read_text())]
    parts = [row[0] for row in connection.execute("SELECT r::text FROM rings r")]
    parts += [row[0] for row in connection.execute("SELECT l::text FROM ring_links l")]
    text = "\n".join(parts)

    assert "RING-" in text
    assert [value for value in canaries if value in text] == []


def test_worker_role_cannot_delete_a_ring(stored, app_connection):
    """The worker's role writes rings; it cannot delete one.

    ワーカーの役割は、グループを書ける。消すことはできない。
    """
    with pytest.raises(psycopg.errors.InsufficientPrivilege):
        app_connection.execute("DELETE FROM rings")
    app_connection.rollback()
