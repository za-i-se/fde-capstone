"""The commands that start, check and stop a demonstration: what they report when parts are missing.

デモを起動・確認・停止するコマンド: 部品が欠けているときに、何を報告するか。
"""

import socket

from riskcopilot.config import Settings
from scripts import demo


def closed_port() -> int:
    """A port on this machine that nothing listens on. / この機械で、何も待ち受けていないポート。"""
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        return probe.getsockname()[1]


def test_check_reports_every_missing_part_by_name_and_does_not_stop_at_the_first(monkeypatch, capsys):
    """Nothing is running: each part is reported as not ready, the database once, and the result is 1.

    何も動いていない: 部品ごとに「準備ができていない」と報告し、データベースは1回だけ報告し、結果は 1。
    """
    nowhere = f"http://127.0.0.1:{closed_port()}"
    for name in ("API", "PROMETHEUS", "GRAFANA"):
        monkeypatch.setattr(demo, name, nowhere)
    settings = Settings(
        _env_file=None,
        postgres_password="x",
        postgres_port=closed_port(),
        qdrant_url=nowhere,
        openai_api_key=None,
    )

    found = demo.checks(settings)
    outcome = demo.report(found)
    printed = capsys.readouterr().out

    assert outcome == 1 and all(not ready for _, ready, _ in found)
    assert [what for what, _, _ in found].count("The database answers") == 1
    assert {"The API answers", "Grafana answers", "Prometheus collects the worker"} <= {
        w for w, _, _ in found
    }
    assert "0 of" in printed and "not ready: The API answers" in printed


def test_all_ready_is_reported_as_zero_and_an_address_that_does_not_answer_is_no_error(capsys):
    """Every check ready: 0. Fetching from a closed port gives status 0 instead of raising.

    すべての検査ができている: 0。閉じたポートからの取得は、例外ではなく、状態 0 を返す。
    """
    assert demo.report([("The API answers", True, "ok"), ("Grafana answers", True, "ok")]) == 0
    assert "2 of 2 ready" in capsys.readouterr().out
    assert demo.fetch(f"http://127.0.0.1:{closed_port()}/health", timeout=1) == (0, "")


def test_process_that_is_gone_is_not_counted_as_running_and_its_note_is_removed(monkeypatch, tmp_path):
    """A note of a process ID that no longer exists, or that is not a number: not running, note deleted.

    もう存在しないプロセスの ID や、数字でないメモ: 動いていない扱いにし、メモを消す。
    """
    monkeypatch.setattr(demo, "STATE", tmp_path)
    (tmp_path / "api.pid").write_text("999999999")
    (tmp_path / "worker.pid").write_text("not a number")

    assert demo.running("api") is None and demo.running("worker") is None and demo.running("other") is None
    assert list(tmp_path.iterdir()) == []
