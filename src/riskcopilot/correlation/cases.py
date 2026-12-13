"""Cases: the alerts of one customer, grouped.

An analyst works on a customer, not on single transactions. When an alert is raised, it joins the
customer's open case; if there is none, one is opened with it. The worker does this in the same
database transaction that stores the alert, so the case exists the moment its first alert does
(NFR-03), and an alert can never be without a case.

"One open case per customer" is enforced by a unique index, not by a lookup in code. The insert
below either opens the case or, on that index, updates the one that is there. It is one
statement, so two alerts of the same customer arriving at once cannot open two cases (NFR-17).

ケース: 1人の顧客のアラートをまとめたもの。

アナリストが相手にするのは、取引1件ではなく、顧客。アラートが出ると、その顧客の開いているケースに
入る。なければ、そのアラートでケースを開く。ワーカーは、これを、アラートを保存するのと同じ
データベースのトランザクションで行う。だから、最初のアラートができた瞬間にケースがあり（NFR-03）、
ケースのないアラートは存在しえない。

「開いているケースは顧客ごとに1つ」は、コードでの検索ではなく、一意インデックスで守る。
下の INSERT は、ケースを開くか、そのインデックスに当たったら、そこにあるケースを更新する。
1つの文なので、同じ顧客のアラートが2つ同時に届いても、ケースが2つ開くことはない（NFR-17）。
"""

from datetime import datetime

import psycopg


def add_alert_to_case(
    connection: psycopg.Connection, customer_ref: str, raised_at: datetime, score: float
) -> int:
    """Put one new alert into the customer's open case, opening the case if needed.

    In: the customer, the time of the alerted transaction and its score.
    Out: the ID of the case the alert now belongs to.

    新しいアラート1件を、その顧客の開いているケースに入れる。なければ、ケースを開く。

    入力: 顧客、アラートになった取引の時刻、そのスコア。
    出力: アラートが属することになったケースの ID。
    """
    row = connection.execute(
        "INSERT INTO cases (customer_ref, opened_at, last_alert_at, alerts, max_score) "
        "VALUES (%s, %s, %s, 1, %s) "
        # A case with no alert was reset for rescoring: its first alert sets times and score afresh.
        # アラートが 0 件のケースは、採点のやり直しのために数え直している途中: 最初のアラートが、
        # 時刻とスコアを新しく入れる。
        "ON CONFLICT (customer_ref) WHERE status = 'open' DO UPDATE SET "
        "alerts = cases.alerts + 1, "
        "opened_at = CASE WHEN cases.alerts = 0 THEN EXCLUDED.opened_at ELSE cases.opened_at END, "
        "last_alert_at = CASE WHEN cases.alerts = 0 THEN EXCLUDED.last_alert_at "
        "ELSE greatest(cases.last_alert_at, EXCLUDED.last_alert_at) END, "
        "max_score = CASE WHEN cases.alerts = 0 THEN EXCLUDED.max_score "
        "ELSE greatest(cases.max_score, EXCLUDED.max_score) END "
        "RETURNING case_id",
        (customer_ref, raised_at, raised_at, score),
    ).fetchone()
    return row[0]
