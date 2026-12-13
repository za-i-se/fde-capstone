"""The clear zone: the one place where clear records are read and protected.

Everything that touches a clear record runs through `in_clear_zone`. It does two things.

1. It keeps exceptions from carrying data out. A parser that fails often quotes its input in the
   error message ("invalid literal: '4226 0592...'"), and a traceback shows the lines around it.
   Whatever is raised inside the zone is replaced by an `IngestionError` that holds only the kind
   of the error, the source and the position of the record. The original exception, its message
   and its traceback are dropped, not chained.
2. It hides the record's sensitive values from the logs for as long as the record is handled
   (see log_safety.hiding), so that a library that logs its input cannot leak a name either.

One error passes through unchanged: `UnprotectedFieldError`. It names a field, never a value, and
the caller needs it to stop the whole file.

平文の範囲: 平文のレコードを読んで保護する、ただ1つの場所。

平文のレコードに触れる処理は、すべて `in_clear_zone` を通す。これは2つのことをする。

1. 例外がデータを外に持ち出さないようにする。失敗した読み取りは、エラーの文章に入力を引用する
   ことが多く（"invalid literal: '4226 0592...'"）、トレースバックにはその前後の行が出る。
   範囲の中で起きた例外は何であれ、エラーの種類・ソース・レコードの位置だけを持つ
   `IngestionError` に置き換える。元の例外とその文章、トレースバックは捨てる（つなげない）。
2. レコードを処理しているあいだ、そのレコードの機密の値をログから伏せる（log_safety.hiding を参照）。
   入力をログに書くライブラリがあっても、氏名が漏れない。

そのまま通すエラーが1つある: `UnprotectedFieldError`。これは項目の名前だけを持ち、値を持たない。
呼び出し側は、ファイル全体を止めるためにこれを必要とする。
"""

from collections.abc import Callable

from riskcopilot.log_safety import hiding
from riskcopilot.protection import UnprotectedFieldError


class IngestionError(Exception):
    """A record could not be ingested. Holds the kind of error and where the record was, no data.

    レコードを取り込めなかった。エラーの種類と、レコードがあった場所だけを持つ。データは持たない。
    """

    def __init__(self, kind: str, source: str, position: int) -> None:
        """Remember the kind of the original error, the source and the record's position.

        元のエラーの種類、ソース、レコードの位置を覚えておく。
        """
        super().__init__(f"{kind} in record {position} of {source}")
        self.kind = kind
        self.source = source
        self.position = position


def in_clear_zone[T](source: str, position: int, work: Callable[[list[str]], T]) -> T:
    """Run `work` on a clear record and return its result.

    In: the source and position of the record (for the error), and the work to do. `work` receives
    a list; the clear values it appends are hidden from the logs until the zone is left.
    Out: what `work` returns. Raises `IngestionError` for any failure inside, and lets
    `UnprotectedFieldError` through.

    The error is raised after the `except` block has ended. At that point no exception is being
    handled, so Python attaches no context to the new error: the original one is gone.

    平文のレコードに対して `work` を実行し、その結果を返す。

    入力: レコードのソースと位置（エラー用）と、行う処理。`work` はリストを受け取る。
    そこに足した平文の値は、範囲を出るまでログから伏せられる。
    出力: `work` が返したもの。中で起きた失敗は何であれ `IngestionError` にし、
    `UnprotectedFieldError` はそのまま通す。

    エラーは、`except` のブロックが終わったあとで出す。その時点では処理中の例外がないので、
    Python は新しいエラーに元の例外を結びつけない。元の例外は消える。
    """
    failure = None
    with hiding() as hidden:
        try:
            return work(hidden)
        except UnprotectedFieldError:
            raise
        except Exception as error:  # noqa: BLE001 - every failure is replaced, whatever its type
            failure = type(error).__name__
    raise IngestionError(failure, source, position)
