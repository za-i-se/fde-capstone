"""Readers: one per raw format. A reader splits a file into items and parses one item into a record.

Splitting (`items`) is cheap and yields (position, item); the position is what identifies a record
when it is rejected (a line number, or the index of an element or file). Parsing (`parse`) turns
one item into a dict whose field names are the ones the protection rules expect. Parsing runs
inside the clear zone, because it is where malformed input makes libraries raise errors that
quote their input.

読み取りの部品: 生の形式ごとに1つ。ファイルを項目に分け、項目1つをレコードに解析する。

分ける処理（`items`）は軽く、（位置、項目）を返す。位置は、レコードが落ちたときにそれを特定する
ためのもの（行番号、または要素やファイルの順番）。解析（`parse`）は、項目1つを辞書にする。
項目名は、保護の規則が期待するものにそろえる。解析は平文の範囲の中で動かす。
壊れた入力に対して、ライブラリが入力を引用したエラーを出すのは、ここだから。
"""

import csv
import email
import json
from collections.abc import Iterator
from datetime import UTC
from email import policy
from pathlib import Path

from defusedxml import ElementTree as SafeET


class CsvReader:
    """A CSV file with a header line. Position: the line number in the file (the header is line 1).

    見出し行のある CSV ファイル。位置: ファイルの行番号（見出しが1行目）。
    """

    def items(self, path: Path) -> Iterator[tuple[int, dict]]:
        """Yield (line number, row) for every data row.

        データの行ごとに（行番号、行）を返す。
        """
        with open(path, encoding="utf-8", newline="") as handle:
            yield from enumerate(csv.DictReader(handle), start=2)

    def parse(self, item: dict) -> dict:
        """The row as a record. A row with too many or too few cells is refused.

        行をレコードとして返す。セルが多すぎる行と少なすぎる行は拒否する。
        """
        if None in item or None in item.values():
            raise ValueError("wrong number of cells")
        return item


class JsonLinesReader:
    """A file with one JSON object per line. Position: the line number.

    1行に JSON のオブジェクトが1つ入ったファイル。位置: 行番号。
    """

    def items(self, path: Path) -> Iterator[tuple[int, str]]:
        """Yield (line number, line) for every line that is not empty.

        空でない行ごとに（行番号、行）を返す。
        """
        with open(path, encoding="utf-8") as handle:
            for number, line in enumerate(handle, start=1):
                if line.strip():
                    yield number, line

    def parse(self, item: str) -> dict:
        """The line as a record. Anything that is not a JSON object is refused.

        行をレコードとして返す。JSON のオブジェクトでないものは拒否する。
        """
        record = json.loads(item)
        if not isinstance(record, dict):
            raise ValueError("not a JSON object")
        return record


class XmlReader:
    """An XML file whose root holds one element per record. Position: the index of the element (from 1).

    The file comes from outside, so it is parsed with defusedxml, which refuses the XML features
    used for attacks (entity expansion, external entities).

    ルート要素の下に、レコードごとの要素が並ぶ XML ファイル。位置: 要素の順番（1から）。

    ファイルは外から来るので、defusedxml で解析する。攻撃に使われる XML の機能
    （エンティティの展開、外部エンティティ）を拒否する。
    """

    def items(self, path: Path) -> Iterator[tuple[int, object]]:
        """Yield (index, element) for every child of the root.

        ルートの子要素ごとに（順番、要素）を返す。
        """
        yield from enumerate(SafeET.parse(path).getroot(), start=1)

    def parse(self, item) -> dict:
        """One element as a flat record: child text by tag, attributes as "Tag@name".

        Example: <Reason code="5201">Merchandise not received</Reason> ->
        {"Reason": "Merchandise not received", "Reason@code": "5201"}.

        要素1つを平らなレコードにする: 子要素の文字はタグ名で、属性は "タグ@名前" で入れる。
        """
        record = {}
        for child in item:
            if child.text is not None and child.text.strip():
                record[child.tag] = child.text
            record.update({f"{child.tag}@{name}": value for name, value in child.attrib.items()})
        return record


class EmlFolderReader:
    """A folder of .eml files, one message per file. Position: the index of the file by name (from 1).

    A mail file wraps and encodes long lines, so a value can be cut in two in the raw file. The
    message is decoded first, and only the decoded text goes on to protection.

    .eml ファイルのフォルダ。1ファイルにメッセージが1通。位置: ファイル名の順の順番（1から）。

    メールのファイルは長い行を折り返して符号化するので、生のファイルでは値が2つに切れることがある。
    先にメッセージを復号し、復号した文章だけを保護に渡す。
    """

    def items(self, path: Path) -> Iterator[tuple[int, Path]]:
        """Yield (index, file) for every .eml file, in name order.

        .eml ファイルごとに（順番、ファイル）を、名前の順に返す。
        """
        yield from enumerate(sorted(path.glob("*.eml")), start=1)

    def parse(self, item: Path) -> dict:
        """One mail file as a record shaped like a text complaint (the ID is the file name).

        メールのファイル1つを、テキストの苦情と同じ形のレコードにする（ID はファイル名）。
        """
        message = email.message_from_bytes(item.read_bytes(), policy=policy.default)
        sender = message["From"].addresses[0]
        received = message["Date"].datetime.astimezone(UTC)
        return {
            "complaint_id": item.stem,
            "received_at": received.strftime("%Y-%m-%dT%H:%M:%SZ"),
            "channel": "email",
            "customer": {"name": sender.display_name, "email": sender.addr_spec},
            "subject": message["Subject"],
            "body": message.get_body(preferencelist=("plain",)).get_content(),
        }
