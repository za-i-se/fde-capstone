"""The fraud side of A2A: what to tell the dispute agent, kept in an outbox, and the sender.

    a case is closed as fraud -> `enqueue` writes the message in the same transaction
    `deliver` (every few seconds, in the API) -> reads the dispute agent's card and checks its
        signature -> sends "message/send" with the token -> stores the Task's result

A message is never lost because the agent was away: it waits as "pending" and is tried again,
up to ten times, after which it is "failed" and shows on the case. Sending twice does no harm: the
dispute agent records each dispute and case once.

A2A の不正の側: dispute のエージェントに伝えること（outbox に置く）と、送る係。

エージェントが止まっていたせいで、メッセージがなくなることはない: "pending" のまま待ち、送り直す。
10 回失敗したら "failed" になり、ケースに出る。2回送っても害はない: dispute のエージェントは、dispute と
ケースの組を1回だけ記録する。
"""

import json
import logging
import urllib.error
import urllib.request
import uuid
from datetime import datetime

import psycopg

from riskcopilot.agents.card import SKILL, verified
from riskcopilot.config import Settings

logger = logging.getLogger("riskcopilot.agents")
MAX_ATTEMPTS = 10
TIMEOUT_SECONDS = 5
MAX_TRANSACTIONS = 500


def enqueue(connection: psycopg.Connection, case_id: int, user_id: str, now: datetime) -> str:
    """Write the message "this case was closed as fraud" into the outbox. The caller commits.

    The message names the case's transactions by ID, who confirmed it and when. Out: the task ID.

    「このケースは不正として閉じられた」というメッセージを、outbox に書く。確定は呼ぶ側。
    メッセージには、ケースの取引の ID、確定した人、時刻を入れる。出力: Task の ID。
    """
    transactions = [
        row[0]
        for row in connection.execute(
            "SELECT t.txn_id FROM transactions t JOIN cases c ON c.customer_ref = t.customer_ref "
            "WHERE c.case_id = %s ORDER BY t.occurred_at DESC LIMIT %s",
            (case_id, MAX_TRANSACTIONS),
        )
    ]
    task_id = uuid.uuid4()
    payload = {
        "skill": SKILL, "case_id": case_id, "transactions": transactions,
        "confirmed_by": user_id, "confirmed_at": now.isoformat(),
    }  # fmt: skip
    connection.execute(
        "INSERT INTO a2a_outbox (task_id, case_id, skill, payload) VALUES (%s, %s, %s, %s)",
        (task_id, case_id, SKILL, json.dumps(payload)),
    )
    return str(task_id)


def _get(url: str) -> dict:
    """Read a JSON document. / JSON の文書を1つ読む。"""
    with urllib.request.urlopen(url, timeout=TIMEOUT_SECONDS) as answer:  # noqa: S310 - our own agent's address
        return json.loads(answer.read())


def _post(url: str, token: str, body: dict) -> dict:
    """Send a JSON-RPC request with the token. / token を付けて、JSON-RPC の依頼を送る。"""
    request = urllib.request.Request(  # noqa: S310 - our own agent's address
        url,
        data=json.dumps(body).encode(),
        headers={"Content-Type": "application/json", "Authorization": f"Bearer {token}"},
        method="POST",
    )
    with urllib.request.urlopen(request, timeout=TIMEOUT_SECONDS) as answer:  # noqa: S310
        return json.loads(answer.read())


def deliver(connection: psycopg.Connection, settings: Settings, get=_get, post=_post) -> dict:
    """Send what waits in the outbox. Out: {"completed", "failed", "pending"} counts of this round.

    The card is read once per round and must be signed by the dispute agent's key and send work to
    the configured address; otherwise nothing is sent and every message stays pending. `get` and
    `post` are replaced in tests.

    outbox で待っているものを送る。出力: この回の {"completed", "failed", "pending"} の数。
    カードは1回の送りにつき1回読む。dispute のエージェントの鍵で署名され、決められた住所に仕事を送らせる
    カードでなければ、何も送らず、すべて pending のままにする。`get` と `post` は、テストで差し替える。
    """
    counts = {"completed": 0, "failed": 0, "pending": 0}
    waiting = connection.execute(
        "SELECT task_id, case_id, payload FROM a2a_outbox WHERE status = 'pending' "
        "ORDER BY created_at LIMIT 20"
    ).fetchall()
    connection.commit()
    if not waiting or not (
        settings.dispute_agent_url and settings.a2a_token and settings.a2a_card_public_key
    ):
        counts["pending"] = len(waiting)
        return counts
    base = settings.dispute_agent_url.rstrip("/")
    try:
        card = get(f"{base}/.well-known/agent-card.json")
        trusted = verified(card, settings.a2a_card_public_key, f"{base}/a2a")
    except (urllib.error.URLError, OSError, ValueError):
        card, trusted = None, False
    for task_id, case_id, payload in waiting:
        if not trusted:
            why = (
                "The dispute agent did not answer."
                if card is None
                else "The Agent Card's signature did not check out."
            )
            _attempt_failed(connection, task_id, why)
            counts["pending"] += 1
            continue
        body = {
            "jsonrpc": "2.0", "id": str(task_id), "method": "message/send",
            "params": {"message": {
                "role": "user", "messageId": str(task_id), "contextId": f"case:{case_id}",
                "parts": [{"kind": "data", "data": payload}],
            }},
        }  # fmt: skip
        try:
            answer = post(card["url"], settings.a2a_token.get_secret_value(), body)
        except (urllib.error.URLError, OSError, ValueError) as error:
            _attempt_failed(connection, task_id, f"The request did not go through ({type(error).__name__}).")
            counts["pending"] += 1
            continue
        task = answer.get("result") or {}
        state = (task.get("status") or {}).get("state")
        if state in ("completed", "failed"):
            artifacts = task.get("artifacts") or [{}]
            result = (artifacts[0].get("parts") or [{}])[0].get("data") if state == "completed" else None
            why = "" if state == "completed" else json.dumps(task.get("status", {}).get("message", {}))[:300]
            connection.execute(
                "UPDATE a2a_outbox SET status = %s, attempts = attempts + 1, result = %s, last_error = %s, "
                "sent_at = now() WHERE task_id = %s",
                (state, json.dumps(result) if result is not None else None, why, task_id),
            )
            counts[state] += 1
        else:
            error = (answer.get("error") or {}).get("message", "No task in the answer.")
            _attempt_failed(connection, task_id, str(error)[:300])
            counts["pending"] += 1
        connection.commit()
    return counts


def _attempt_failed(connection: psycopg.Connection, task_id: uuid.UUID, why: str) -> None:
    """Count a failed attempt; after the last one the message is "failed".

    失敗した試みを数える。最後の1回のあとは "failed"。
    """
    connection.execute(
        "UPDATE a2a_outbox SET attempts = attempts + 1, last_error = %s, "
        "status = CASE WHEN attempts + 1 >= %s THEN 'failed' ELSE 'pending' END WHERE task_id = %s",
        (why, MAX_ATTEMPTS, task_id),
    )
    connection.commit()
