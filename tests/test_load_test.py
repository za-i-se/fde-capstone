"""The parts of the load test that decide what is sent and how the numbers are read (scripts/load_test.py).

負荷テストのうち、何を送るかと、数字をどう読むかを決める部分（scripts/load_test.py）。
"""

import json
from datetime import datetime

from riskcopilot.api.services import Services
from riskcopilot.config import Settings
from riskcopilot.copilot.chat import Reply
from scripts import load_test


def test_events_are_due_by_the_clock_at_the_rate_of_each_phase():
    """Two seconds at 5 a second, then one second at 10: twenty events, evenly spaced within a phase.

    5 件/秒 を2秒、そのあと 10 件/秒 を1秒: 20 件。区間の中では、等しい間隔で並ぶ。
    """
    due = load_test.due_times([(2, 5), (1, 10)])

    assert len(due) == 20
    assert due[:3] == [0.0, 0.2, 0.4]
    assert due[10] == 2.0 and round(due[11] - due[10], 6) == 0.1
    assert due == sorted(due)


def template(txn_id: str, at: str, refund_of: str | None = None) -> dict:
    """One kept event as ingestion would have published it. / 取り込みが出したはずのイベントを1つ。"""
    event = {"txn_id": txn_id, "occurred_at": at, "refund_of": refund_of, "customer_ref": "CUST-1"}
    return {"key": "CUST-1", "event": event}


def test_events_sent_again_have_new_ids_and_later_dates_and_keep_their_key():
    """The second round repeats the dataset under new IDs, later by the dataset's own length.

    A refund points to the purchase of its own round, so the reference still finds a transaction.

    2周めは、データセットを新しい ID で繰り返す。日時は、データセットの長さだけあとになる。

    返金は、同じ周の購入を指す。だから、参照先の取引が見つかる。
    """
    replay = load_test.Replay(
        [
            template("T-2", "2026-11-02T00:00:00+00:00", refund_of="T-1"),
            template("T-1", "2026-11-01T00:00:00+00:00"),
        ],
        "ab",
    )
    sent = [(key, json.loads(body)) for key, body in (replay.event(number) for number in range(4))]
    ids = [event["txn_id"] for _, event in sent]
    dates = [datetime.fromisoformat(event["occurred_at"]) for _, event in sent]

    assert ids == ["T-1-ab0", "T-2-ab0", "T-1-ab1", "T-2-ab1"]
    assert [event["refund_of"] for _, event in sent] == [None, "T-1-ab0", None, "T-1-ab1"]
    assert {key for key, _ in sent} == {"CUST-1"}
    assert dates == sorted(dates) and dates[2] - dates[0] == replay.length


def test_percentile_is_the_nearest_rank():
    """Of 1 to 100, the 50th, 95th and 99th percentiles are 50, 95 and 99; of one value, that value.

    1 から 100 までなら、50・95・99 パーセンタイルは 50・95・99。値が1つなら、その値。
    """
    ordered = [float(n) for n in range(1, 101)]

    assert [load_test.percentile(ordered, share) for share in (0.50, 0.95, 0.99)] == [50.0, 95.0, 99.0]
    assert load_test.percentile([7.0], 0.99) == 7.0


def test_stand_in_model_asks_for_a_tool_first_and_answers_from_its_result():
    """Two calls for one question, as with the real model; here without waiting.

    質問1つにつき呼び出しは2回。本物のモデルと同じ。ここでは、待たずに確かめる。
    """
    model = load_test.SlowModel([0.0])

    first = model([{"role": "user", "content": "Which disputes are at risk?"}], Reply)
    second = model([{"role": "user", "content": "..."}, {"result": "call-deadlines", "output": "{}"}], Reply)

    assert [call.name for call in first] == ["deadlines_at_risk"]
    assert isinstance(second, Reply) and len(second.statements) == 1
    assert model.calls == 2


def test_api_keeps_as_many_database_connections_as_the_settings_say(database):
    """The size of the pool is a setting; its default is the number of request threads.

    プールの大きさは設定で決まる。既定値は、リクエストを処理するスレッドの数。
    """
    assert Settings.model_fields["db_pool_max"].default == 40
    services = Services(settings=Settings(db_pool_max=3), database=database["app"])
    try:
        assert services.pool.max_size == 3
    finally:
        services.close()
