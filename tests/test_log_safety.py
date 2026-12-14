"""The safety net that blanks sensitive values in the application's own log lines (LEAK-03).

アプリ自身のログの行にある機密の値を伏せる安全網を確かめる（LEAK-03）。
"""

import json
import logging

import pytest

from riskcopilot.log_safety import install_log_redaction
from riskcopilot.protection.text import redact


@pytest.fixture
def redacting(monkeypatch):
    """Install the log redaction for one test and restore the normal record factory afterwards.

    テスト1つのあいだだけログの伏せ字を有効にし、終わったら元のレコードの作り方に戻す。
    """
    import riskcopilot.log_safety as log_safety

    original = logging.getLogRecordFactory()
    monkeypatch.setattr(log_safety, "_installed", False)
    install_log_redaction()
    yield
    logging.setLogRecordFactory(original)


def test_redact_blanks_what_the_patterns_recognise():
    """Card numbers, CVVs, secrets, emails, phone numbers and IP addresses become markers.

    カード番号、CVV、シークレット、メール、電話番号、IP アドレスは、目印になる。
    """
    line = (
        "retry for vedant.doctor62542@mail.example (+918946840087) from 100.66.203.9: "
        "card_number=4001317634757180 cvv=524 X-Api-Key=pgw_live_b432f3c9c1331550467618b1deeca81c"
    )

    assert redact(line) == (
        "retry for [email redacted] ([phone redacted]) from [ip redacted]: "
        "card_number=[pan redacted] cvv=[CVV removed] X-Api-Key=[SECRET:api_key removed]"
    )
    assert redact("scored T-0000123 for M-20025 in 12 ms") == "scored T-0000123 for M-20025 in 12 ms"


def test_log_lines_and_tracebacks_are_redacted(redacting, caplog):
    """A value that slips into a log call or an exception message does not reach the log output.

    ログの呼び出しや例外のメッセージに紛れ込んだ値は、ログの出力に届かない。
    """
    logger = logging.getLogger("riskcopilot.test")
    caplog.set_level(logging.DEBUG)

    logger.info(
        "could not parse row for %s paying with %s", "vedant.doctor62542@mail.example", "4001317634757180"
    )
    try:
        raise ValueError("bad card 4001317634757180 from 100.66.203.9")
    except ValueError:
        logger.exception("ingestion failed")
    output = "\n".join(logging.Formatter().format(record) for record in caplog.records)

    assert "vedant.doctor62542" not in output
    assert "4001317634757180" not in output
    assert "100.66.203.9" not in output
    assert "[email redacted]" in output
    assert "ValueError: bad card [pan redacted] from [ip redacted]" in output
    assert "ingestion failed" in output


def test_the_web_servers_own_log_lines_stay_readable_and_are_redacted(redacting):
    """The server's formatters read the arguments of its records again; they still work, on redacted values.

    An access line keeps its five parts with the client address blanked; a start-up line whose
    coloured copy is filled from the arguments shows its number; a value in an argument is blanked.

    Web サーバーの書式は、レコードの引数をもう一度読む。それでも動き、読むのは伏せたあとの値になる。
    アクセスログの行は、5つの部分を保ち、接続元のアドレスは伏せられる。引数から埋める色つきの起動の行には、
    番号が出る。引数に入った値は、伏せられる。
    """
    from uvicorn.logging import AccessFormatter, DefaultFormatter

    def record(name: str, message: str, *args, **extra) -> logging.LogRecord:
        """A record as the server's logger would create it. / サーバーのロガーが作るのと同じレコード。"""
        return logging.getLogger(name).makeRecord(
            name, logging.INFO, __file__, 1, message, args, None, extra=extra
        )

    access = record(
        "uvicorn.access",
        '%s - "%s %s HTTP/%s" %d',
        "100.66.203.9:51234",
        "GET",
        "/api/cases?mine=true",
        "1.1",
        200,
    )
    started = record(
        "uvicorn.error", "Started server process [%d]", 4321, color_message="Started server process [%d]"
    )
    refused = record("uvicorn.error", "Invalid request from %s", "vedant.doctor62542@mail.example")
    plain = record("uvicorn.error", "Bad header from 100.66.203.9")
    line = AccessFormatter('%(client_addr)s - "%(request_line)s" %(status_code)s', use_colors=False)

    assert line.format(access) == '[ip redacted]:51234 - "GET /api/cases?mine=true HTTP/1.1" 200 OK'
    assert DefaultFormatter("%(message)s", use_colors=True).format(started) == "Started server process [4321]"
    assert logging.Formatter().format(refused) == "Invalid request from [email redacted]"
    assert logging.Formatter().format(plain) == "Bad header from [ip redacted]"


def test_no_planted_value_that_a_pattern_can_see_survives_in_a_log_line(out, redacting, caplog):
    """Every planted value except names is logged on purpose; none of them reaches the output.

    Names cannot be recognised by a pattern. They stay out of logs by the rule "log IDs, not values".

    氏名以外の仕込んだ値を、わざと全部ログに書く。出力には1つも届かない。

    氏名はパターンでは見分けられない。氏名は「値ではなく ID をログに書く」という決まりで、ログに入れない。
    """
    canaries = json.loads((out / "canaries.json").read_text())
    values = [c["value"] for c in canaries if c["type"] != "name"]
    labels = {
        "bank_account": "account",
        "secret_password": "password",
        "secret_bearer_token": "Authorization: Bearer",
    }
    logger = logging.getLogger("riskcopilot.test")
    caplog.set_level(logging.DEBUG)

    for canary in canaries:
        if canary["type"] != "name":
            logger.debug("debug dump %s %s done", labels.get(canary["type"], canary["type"]), canary["value"])
    output = "\n".join(record.getMessage() for record in caplog.records)

    assert len(values) > 50
    assert [value for value in values if value in output] == []
