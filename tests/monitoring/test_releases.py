"""The health check of the release that scores now (riskcopilot.monitoring.releases).

いま採点しているリリースの健康の検査（riskcopilot.monitoring.releases）。
"""

from riskcopilot.monitoring import releases
from riskcopilot.scoring.history import running_rules


def newer_release(connection, scores: int, every: int) -> None:
    """Make the newest `scores` scores those of a later release that alerts on one in `every`.

    新しいほうから `scores` 件のスコアを、あとのリリースのものにする。そのリリースは、`every` 件に1件を
    アラートにする。
    """
    picked = [
        row[0]
        for row in connection.execute(
            "SELECT s.txn_id FROM scores s JOIN transactions t USING (txn_id) "
            "ORDER BY t.occurred_at DESC, t.txn_id DESC LIMIT %s",
            (scores,),
        )
    ]
    connection.execute(
        "UPDATE scores SET rules_version = 'rules-later', band = 'none', "
        "scored_at = now() + interval '1 hour' "
        "WHERE txn_id = ANY(%s)",
        (picked,),
    )
    connection.execute("UPDATE scores SET band = 'high' WHERE txn_id = ANY(%s)", (picked[::every],))


def test_every_score_names_the_rules_that_made_it(loaded):
    """The worker stored each score with the rules version of the running code.

    ワーカーは、スコアごとに、動いているコードのルールの版を保存した。
    """
    versions = loaded.execute("SELECT DISTINCT rules_version FROM scores").fetchall()

    assert versions == [(running_rules(),)] and running_rules().startswith("rules-")


def test_one_release_alone_is_healthy_and_its_share_of_alerts_is_read(loaded):
    """With one release there is nothing to compare with; its share is that of its newest scores.

    リリースが1つだけなら、比べる相手がない。割合は、そのリリースの新しいスコアから読む。
    """
    found = releases.health(loaded)
    alerts = loaded.execute(
        "SELECT count(*) FILTER (WHERE band <> 'none') FROM "
        "(SELECT band FROM scores ORDER BY scored_at DESC, txn_id LIMIT 2000) newest"
    ).fetchone()[0]
    loaded.rollback()

    assert found["healthy"] and found["before"] is None
    assert (found["now"]["scored"], found["now"]["alerts"]) == (2000, alerts)


def test_release_that_alerts_twice_as_often_as_the_one_before_is_unhealthy(loaded):
    """600 scores of a later release, every second an alert: unhealthy, and the sentence says why.

    あとのリリースのスコア 600 件のうち、2件に1件がアラート: 異常と判定し、理由を文で言う。
    """
    newer_release(loaded, 600, 2)
    found = releases.health(loaded)
    loaded.rollback()

    assert not found["healthy"]
    assert found["now"]["rules_version"] == "rules-later" and found["now"]["share"] == 0.5
    assert found["before"]["rules_version"] == running_rules()
    assert "50.0%" in found["reason"]


def test_release_with_the_same_share_of_alerts_is_healthy(loaded):
    """A later release that alerts about as often as the one before passes the check.

    あとのリリースが、前のリリースと同じくらいの割合でアラートを出すなら、検査を通る。
    """
    newer_release(loaded, 600, 6)
    found = releases.health(loaded)
    loaded.rollback()

    assert found["healthy"] and found["now"]["rules_version"] == "rules-later"


def test_release_is_not_judged_on_a_handful_of_transactions(loaded):
    """100 scores, every one an alert, are too few to judge: the check waits for more.

    100 件のスコアが全部アラートでも、判断するには少なすぎる: 検査は、もっとたまるのを待つ。
    """
    newer_release(loaded, 100, 1)
    found = releases.health(loaded)
    loaded.rollback()

    assert found["healthy"] and "judged from 200" in found["reason"]
