"""Inspection of a file somebody hands over, before anything of it is admitted.

    uv run python -m riskcopilot.inspection path/to/file-or-folder-or-zip [--out report.json]

A file from outside is not trusted: not its name, not its extension, not its columns, not its
content. The inspection reads it without running anything and without writing to the tables of
the system, and says what would be stopped at three levels:

- the whole file is refused (a program, a PDF with active content, an archive that writes outside
  its folder, a file that is not what its name says);
- single rows are stopped, each with its reason (a card verification value, a formula a
  spreadsheet would run, text written to steer a language model, a broken value, a duplicate);
- rows that pass are looked at as transactions, and those that look like fraud are named.

A card number in clear does not stop a row: it is counted, and it would be replaced by a token on
admission, as in ordinary ingestion. No value that was found is printed or written to the report:
row numbers, column names and counts only.

外から渡されたファイルを、何かを受け入れる前に調べる。

外から来たファイルは信用しない。名前も、拡張子も、列も、中身も。調べるときは、何も実行せず、
システムのテーブルにも書き込まずに読み、3つの段階で「何を止めるか」を言う:

- ファイルごと断る（プログラム、仕掛けのある PDF、フォルダーの外に書き込むアーカイブ、名前と中身が
  違うファイル）。
- 行を1つずつ止める。それぞれに理由を付ける（カードのセキュリティコード、表計算ソフトが実行する式、
  言語モデルを操るための文章、壊れた値、重複）。
- 通った行は取引として見て、不正らしいものを挙げる。

カード番号がそのまま入っていても、行は止めない。件数を数え、受け入れるときにはトークンに置き換える
（ふつうの取り込みと同じ）。見つけた値は、表示もしないし、報告にも書かない。書くのは、行番号、
列の名前、件数だけ。
"""

from riskcopilot.inspection.report import FileReport, Finding, inspect, render

__all__ = ["FileReport", "Finding", "inspect", "render"]
