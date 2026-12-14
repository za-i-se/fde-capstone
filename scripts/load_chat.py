"""The people of the copilot load test, for Locust: log in, look at the queues, ask a question, repeat.

Started by scripts/load_test.py with `uvx locust@2.48.0 -f scripts/load_chat.py ...`. It runs in
Locust's own environment, so it imports nothing of the application; what it needs comes in the
environment: the password of the load users (generated for the run), how many users there are,
and the header the console sends.

コパイロットの負荷テストに出てくる人たち（Locust 用）: ログインし、キューを見て、質問する。これを繰り返す。

scripts/load_test.py が `uvx locust@2.48.0 -f scripts/load_chat.py ...` で起動する。Locust 自身の環境で
動くので、アプリのコードは読み込まない。必要なものは、環境変数で受け取る: 負荷用の利用者のパスワード
（実行ごとに生成）、利用者の数、コンソールが送るヘッダー。
"""

import itertools
import os

from locust import HttpUser, between, task

HEADERS = {"X-Requested-With": os.environ["LOAD_CONSOLE_HEADER"]}
QUESTIONS = (
    "Which open disputes will miss their response deadline in the next 48 hours?",
    "Why did merchant M-20431's refund rate triple this week? Is it fraud, an operational issue or abuse?",
    "Which fraud rings are active right now, and how many cases does each have?",
    "What evidence is needed to contest a dispute about goods that were not received?",
)
_numbers = itertools.count()


class Analyst(HttpUser):
    """One analyst at the console. / コンソールの前の、アナリスト1人。"""

    wait_time = between(1, 3)

    def on_start(self):
        """Log in as a load user of one's own. / 自分専用の負荷用の利用者としてログインする。"""
        self.number = next(_numbers) % int(os.environ["LOAD_USERS"])
        body = {"user_id": f"u-load-{self.number:03d}", "password": os.environ["LOAD_PASSWORD"]}
        self.client.post("/api/login", json=body, headers=HEADERS, name="login")
        self.asked = 0

    @task
    def work(self):
        """Look at the two queues, then ask the copilot. / 2つのキューを見てから、コパイロットに尋ねる。"""
        self.client.get("/api/cases?limit=50&offset=0", name="queue of cases")
        self.client.get("/api/disputes?limit=200", name="queue of disputes")
        question = QUESTIONS[(self.number + self.asked) % len(QUESTIONS)]
        self.asked += 1
        with self.client.post(
            "/api/chat",
            json={"message": question},
            headers=HEADERS,
            name="copilot answer",
            catch_response=True,
        ) as answer:
            if answer.status_code != 200 or answer.json().get("status") != "answered":
                answer.failure(f"status {answer.status_code}")
