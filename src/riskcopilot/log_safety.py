"""A safety net for the application's own logs: sensitive values are blanked before a line is written.

The rule is that code logs IDs and tokens, never values. Rules get broken: an exception message
quotes its input, a library logs a request. So every log record, from any logger, passes through
`redact` when it is created. What the patterns recognise (card numbers, CVVs, secrets, emails,
phone numbers, IP addresses, account numbers, device fingerprints) is replaced by a marker.

    install_log_redaction()        # once, at process start

The traceback of an exception is redacted too, because the text of an exception often contains
the value that caused it.

Patterns cannot recognise a name. While ingestion handles a record it knows that record's
sensitive values, names included, and registers them with `hiding(...)`. Until the record is
done, any log line that contains one of them has it blanked, whatever kind of value it is.

アプリ自身のログのための安全網: 行が書かれる前に、機密の値を伏せる。

決まりは「コードは ID とトークンをログに書き、値は書かない」。決まりは破られることがある:
例外のメッセージが入力を引用する、ライブラリがリクエストをログに書く、など。そこで、どのロガーの
ログのレコードも、作られた時点で `redact` に通す。パターンが見分けるもの（カード番号、CVV、
シークレット、メール、電話番号、IP アドレス、口座番号、端末の指紋）は目印に置き換わる。

例外のトレースバックも伏せる。例外の文章には、原因になった値が入っていることが多いため。

パターンでは、氏名を見分けられない。取り込みは、レコードを処理しているあいだ、そのレコードの
機密の値（氏名を含む）を知っているので、それを `hiding(...)` で登録する。そのレコードが終わるまで、
登録した値を含むログの行は、値の種類にかかわらず、その部分が伏せられる。
"""

import logging
import re
import traceback
from collections.abc import Iterator
from contextlib import contextmanager
from contextvars import ContextVar

from riskcopilot.protection.text import redact

_installed = False
_hidden: ContextVar[list[str] | None] = ContextVar("hidden_values", default=None)
HIDDEN_MARKER = "[value redacted]"
MIN_HIDDEN_CHARS = 3
# The loggers of the web server (uvicorn, uvicorn.error, uvicorn.access) start with this name.
# Web サーバーのロガー（uvicorn、uvicorn.error、uvicorn.access）は、この名前で始まる。
SERVER_LOGGER = "uvicorn"


@contextmanager
def hiding() -> Iterator[list[str]]:
    """Blank given values in every log line for as long as the block runs.

    The block receives a list; values appended to it are hidden from then on. The list is dropped
    when the block ends, so the values are not kept in memory longer than their record.

        with hiding() as values:
            values.append(customer_name)
            ...

    ブロックが動いているあいだ、渡した値をすべてのログの行で伏せる。

    ブロックはリストを受け取る。そこに足した値は、その時点から伏せられる。ブロックが終わると
    リストは捨てられるので、値がそのレコードより長くメモリに残ることはない。
    """
    values: list[str] = []
    token = _hidden.set(values)
    try:
        yield values
    finally:
        values.clear()
        _hidden.reset(token)


def make_safe(text: str) -> str:
    """Blank the currently hidden values in `text`, then everything the patterns recognise.

    Hidden values are matched whatever their case, as whole words, longest first.

    `text` の中の、いま登録されている値を伏せ、そのあとパターンが見分けるものをすべて伏せる。

    登録した値は、大文字小文字を区別せず、単語の単位で、長いものから先に探す。
    """
    values = _hidden.get() or []
    for value in sorted({v for v in values if len(v) >= MIN_HIDDEN_CHARS}, key=len, reverse=True):
        text = re.sub(rf"(?<!\w){re.escape(value)}(?!\w)", HIDDEN_MARKER, text, flags=re.IGNORECASE)
    return redact(text)


def install_log_redaction() -> None:
    """Make every new log record pass through `make_safe`. Calling it again changes nothing.

    これ以降に作られるログのレコードを、すべて `make_safe` に通す。もう一度呼んでも何も変わらない。
    """
    global _installed
    if _installed:
        return
    make_record = logging.getLogRecordFactory()

    def safe_record(*args, **kwargs) -> logging.LogRecord:
        """Create the record as usual, then replace its message and traceback by redacted text.

        A record of the web server keeps its arguments, each redacted, because the server's
        formatters need them.

        いつもどおりレコードを作り、そのメッセージとトレースバックを、伏せたあとの文章に置き換える。
        Web サーバーのレコードは、引数を残し、1つずつ伏せる。サーバーの書式が、引数を必要とするため。
        """
        record = make_record(*args, **kwargs)
        if record.name.split(".")[0] == SERVER_LOGGER and isinstance(record.args, tuple):
            # The web server's formatters read the arguments again (the parts of an access line,
            # a coloured copy of the message), so its records keep them, each made safe on its own.
            # Its message templates are constants of the server's code; they pass the net as well.
            # Web サーバーの書式は、引数をもう一度読む（アクセスログの各部分、色つきのメッセージ）。
            # だから、サーバーのレコードは引数を残し、1つずつ伏せる。
            # メッセージのひな形は、サーバーのコードの定数。それも、安全網に通す。
            record.msg = make_safe(str(record.msg))
            record.args = tuple(
                part if isinstance(part, int | float | None) else make_safe(str(part)) for part in record.args
            )
        else:
            record.msg = make_safe(record.getMessage())
            record.args = None
        if record.exc_info:
            record.exc_text = make_safe("".join(traceback.format_exception(*record.exc_info)).rstrip("\n"))
            record.exc_info = None
        return record

    logging.setLogRecordFactory(safe_record)
    _installed = True
