"""A safety net for the application's own logs: sensitive values are blanked before a line is written.

The rule is that code logs IDs and tokens, never values. Rules get broken: an exception message
quotes its input, a library logs a request. So every log record, from any logger, passes through
`redact` when it is created. What the patterns recognise (card numbers, CVVs, secrets, emails,
phone numbers, IP addresses, account numbers, device fingerprints) is replaced by a marker.

    install_log_redaction()        # once, at process start

The traceback of an exception is redacted too, because the text of an exception often contains
the value that caused it.

アプリ自身のログのための安全網: 行が書かれる前に、機密の値を伏せる。

決まりは「コードは ID とトークンをログに書き、値は書かない」。決まりは破られることがある:
例外のメッセージが入力を引用する、ライブラリがリクエストをログに書く、など。そこで、どのロガーの
ログのレコードも、作られた時点で `redact` に通す。パターンが見分けるもの（カード番号、CVV、
シークレット、メール、電話番号、IP アドレス、口座番号、端末の指紋）は目印に置き換わる。

例外のトレースバックも伏せる。例外の文章には、原因になった値が入っていることが多いため。
"""

import logging
import traceback

from riskcopilot.protection.text import redact

_installed = False


def install_log_redaction() -> None:
    """Make every new log record pass through `redact`. Calling it again changes nothing.

    これ以降に作られるログのレコードを、すべて `redact` に通す。もう一度呼んでも何も変わらない。
    """
    global _installed
    if _installed:
        return
    make_record = logging.getLogRecordFactory()

    def safe_record(*args, **kwargs) -> logging.LogRecord:
        """Create the record as usual, then replace its message and traceback by redacted text.

        いつもどおりレコードを作り、そのメッセージとトレースバックを、伏せたあとの文章に置き換える。
        """
        record = make_record(*args, **kwargs)
        record.msg = redact(record.getMessage())
        record.args = None
        if record.exc_info:
            record.exc_text = redact("".join(traceback.format_exception(*record.exc_info)).rstrip("\n"))
            record.exc_info = None
        return record

    logging.setLogRecordFactory(safe_record)
    _installed = True
