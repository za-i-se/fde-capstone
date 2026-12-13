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

from riskcopilot.ingestion.documents import image_text, pdf_text
from riskcopilot.protection.text import LABELLED_NAME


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


class EvidenceReader:
    """Merchant evidence: a folder with `uploads.csv` and the uploaded PDFs and scanned images.

    Position: the line number in `uploads.csv`. The files of one dispute form a pack, and a pack
    is read as a whole: a name that stands after a label in one document ("Customer: ...") is
    handed to every document of the pack as a value to look for. The merchant's support notes
    have no labelled field, and a language model alone does not find every name in them.

    加盟店の証拠: `uploads.csv` と、アップロードされた PDF・スキャン画像が入ったフォルダ。

    位置: `uploads.csv` の行番号。同じ異議のファイルは1つのまとまりで、まとまりごとに読む:
    ある文書でラベルのあとにあった氏名（"Customer: ..."）を、そのまとまりのすべての文書に
    「探す値」として渡す。加盟店のサポートのメモにはラベルつきの記入欄がなく、
    言語モデルだけでは、そこにある氏名をすべては見つけられない。
    """

    def __init__(self) -> None:
        """Start with no pack in memory.

        まとまりを何もメモリに持たない状態で始める。
        """
        self._rows: dict[str, list[dict]] = {}
        self._pack_id: str | None = None
        self._pack: dict[str, tuple[str | None, str]] = {}

    def items(self, path: Path) -> Iterator[tuple[int, dict]]:
        """Yield (line number, upload row) for every uploaded file, dispute by dispute.

        アップロードされたファイルごとに（行番号、アップロードの行）を、異議ごとにまとめて返す。
        """
        with open(path / "uploads.csv", encoding="utf-8", newline="") as handle:
            rows = [
                (number, row | {"folder": path}) for number, row in enumerate(csv.DictReader(handle), start=2)
            ]
        self._rows = {}
        for _, row in rows:
            self._rows.setdefault(row["dispute_id"], []).append(row)
        yield from sorted(rows, key=lambda item: (item[1]["dispute_id"], item[0]))

    def parse(self, item: dict) -> dict:
        """One uploaded file as a record: its text, how the text was obtained and the pack's names.

        The text of a PDF goes to `body`; text read by OCR goes to `body_from_ocr`, which is
        protected more strictly. An image that cannot be read gets neither.

        アップロードされたファイル1つをレコードにする: 文章、文章の得かた、まとまりの中の氏名。

        PDF の文章は `body` に、OCR で読んだ文章は `body_from_ocr` に入れる。後者は、より厳しく保護される。
        読めない画像には、どちらも入らない。
        """
        if item["dispute_id"] != self._pack_id:
            self._load_pack(item["dispute_id"])
        text, extraction = self._pack[item["file_name"]]
        if extraction == "failed":
            raise ValueError("unreadable evidence file")
        names = sorted(
            {name.strip() for other, _ in self._pack.values() for name in LABELLED_NAME.findall(other or "")}
        )
        record = {
            "evidence_id": item["evidence_id"],
            "dispute_id": item["dispute_id"],
            "merchant_id": item["merchant_id"],
            "uploaded_at": item["uploaded_at"],
            "file_name": item["file_name"],
            "declared_type": item["declared_type"],
            "format": "pdf" if item["file_name"].endswith(".pdf") else "image",
            "extraction": extraction,
            "names_in_pack": names,
        }
        if text is not None:
            record["body_from_ocr" if extraction == "ocr" else "body"] = text
        return record

    def _load_pack(self, dispute_id: str) -> None:
        """Read the text of every file of one dispute, and forget the pack read before.

        A file that cannot be read is marked "failed"; it does not stop the other files of the pack.

        1つの異議のファイルすべての文章を読み、前に読んだまとまりは忘れる。

        読めないファイルには "failed" の印を付ける。同じまとまりのほかのファイルは止めない。
        """
        self._pack_id = dispute_id
        self._pack = {}
        for row in self._rows[dispute_id]:
            file = row["folder"] / row["file_name"]
            try:
                if file.suffix == ".pdf":
                    self._pack[row["file_name"]] = (pdf_text(file), "pdf")
                else:
                    text = image_text(file)
                    self._pack[row["file_name"]] = (text, "ocr" if text is not None else "unreadable")
            except Exception:  # noqa: BLE001 - a broken file must not take its pack down with it
                self._pack[row["file_name"]] = (None, "failed")


class PolicyReader:
    """Internal policies: a folder with `register.csv` and one PDF per policy.

    Position: the line number in `register.csv`.

    社内のポリシー: `register.csv` と、ポリシー1本につき PDF 1つが入ったフォルダ。

    位置: `register.csv` の行番号。
    """

    def items(self, path: Path) -> Iterator[tuple[int, dict]]:
        """Yield (line number, register row) for every policy.

        ポリシーごとに（行番号、一覧の行）を返す。
        """
        with open(path / "register.csv", encoding="utf-8", newline="") as handle:
            for number, row in enumerate(csv.DictReader(handle), start=2):
                yield number, row | {"folder": path}

    def parse(self, item: dict) -> dict:
        """One policy as a record: the fields of the register and the text of its PDF.

        ポリシー1本をレコードにする: 一覧の項目と、PDF の文章。
        """
        record = {name: value for name, value in item.items() if name != "folder"}
        return record | {"body": pdf_text(item["folder"] / item["file_name"])}
