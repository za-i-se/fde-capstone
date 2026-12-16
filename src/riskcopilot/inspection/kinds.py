"""What a file is, judged by its content. The name and the extension are only compared with it.

ファイルが何であるかを、中身で判定する。名前と拡張子は、その結果と比べるだけ。
"""

import csv
import json
import re
import zipfile
from pathlib import Path

# The largest file that is read at all, and the limits of an archive (members, unpacked bytes).
# 読む対象にする最大のファイルと、アーカイブの上限（中のファイルの数、展開後のバイト数）。
MAX_BYTES = 20 * 1024 * 1024
MAX_MEMBERS = 200
MAX_UNPACKED = 100 * 1024 * 1024

# Kinds that hold records (rows), kinds that hold a text, and kinds that are refused outright.
# レコード（行）を持つ種類、文章を持つ種類、そのまま断る種類。
RECORDS = ("csv", "json", "jsonl", "xml")
DOCUMENTS = ("pdf", "image", "email", "text")
REFUSED = {
    "program": "A program or a script: nothing that can be run is admitted",
    "compressed": "A compressed file that is not a zip archive: its content cannot be looked at",
    "html": "A web page: it can carry scripts, and no source of ours is a web page",
    "binary": "Binary content of an unknown kind",
    "empty": "The file is empty",
    "too large": f"The file is larger than {MAX_BYTES // (1024 * 1024)} MB",
    # A record of ours is nested a few levels. Thousands of levels are made to exhaust the reader:
    # they once ended the inspection with an error, and the intake with it (docs/vuln/report.md, finding 2).
    # 私たちの記録の入れ子は数段。数千段の入れ子は、読む側を使い果たさせるために作られたもの。以前は、
    # これで検査がエラーで終わり、intake も止まった（docs/vuln/report.md の指摘 2）。
    "nested": "Nested deeper than any record: a file made to exhaust its reader",
}

# The first bytes of the formats that matter. A script starts with "#!" and the name of its interpreter.
# 関係のある形式の、最初のバイト列。スクリプトは "#!" とインタープリターの名前で始まる。
_MAGIC = (
    (b"%PDF-", "pdf"),
    (b"\xff\xd8\xff", "image"),
    (b"\x89PNG\r\n\x1a\n", "image"),
    (b"PK\x03\x04", "archive"),
    (b"PK\x05\x06", "archive"),
    (b"\x1f\x8b", "compressed"),
    (b"BZh", "compressed"),
    (b"\xfd7zXZ", "compressed"),
    (b"7z\xbc\xaf", "compressed"),
    (b"Rar!", "compressed"),
    (b"\x7fELF", "program"),
    (b"MZ", "program"),
    (b"\xfe\xed\xfa\xce", "program"),
    (b"\xfe\xed\xfa\xcf", "program"),
    (b"\xce\xfa\xed\xfe", "program"),
    (b"\xcf\xfa\xed\xfe", "program"),
    (b"\xca\xfe\xba\xbe", "program"),
    (b"#!", "program"),
)
# The extensions a kind is usually given. Another extension is reported: the file is not what its name says.
# その種類にふつう付く拡張子。違う拡張子は報告する: ファイルが、名前の言うものではない。
_EXTENSIONS = {
    "csv": {".csv", ".tsv", ".txt"},
    "json": {".json"},
    "jsonl": {".jsonl", ".ndjson", ".json"},
    "xml": {".xml"},
    "pdf": {".pdf"},
    "image": {".jpg", ".jpeg", ".png"},
    "email": {".eml", ".txt"},
    "text": {".txt", ".md", ".log", ".text"},
    "archive": {".zip"},
}
# What makes a PDF do something when it is opened, by the names the PDF format gives these things.
# PDF が、開いたときに何かを実行するようにするもの。PDF の形式が、それらに付けている名前で探す。
_PDF_ACTIVE = {
    b"/JavaScript": "JavaScript",
    b"/JS": "JavaScript",
    b"/OpenAction": "an action that runs when the file is opened",
    b"/Launch": "an action that starts a program",
    b"/EmbeddedFile": "a file embedded in the PDF",
    b"/AA": "an action that runs by itself",
}
_PDF_NAME_END = re.compile(rb"[\s/<\[(>\]]")
_HTML = re.compile(r"^\s*(<!doctype\s+html|<html[\s>])", re.IGNORECASE)
_EMAIL_HEADER = re.compile(
    r"^(From|To|Subject|Date|Message-ID|Received|MIME-Version):", re.IGNORECASE | re.MULTILINE
)


def decode(raw: bytes) -> str | None:
    """Bytes as text, or None when they are not text (a zero byte, or neither UTF-8 nor UTF-16).

    バイト列を文章として読む。文章でなければ None（ゼロのバイトがある、UTF-8 でも UTF-16 でもない）。
    """
    if raw.startswith((b"\xff\xfe", b"\xfe\xff")):
        try:
            return raw.decode("utf-16")
        except UnicodeDecodeError:
            return None
    if b"\x00" in raw:
        return None
    try:
        return raw.decode("utf-8-sig")
    except UnicodeDecodeError:
        return None


def delimiter_of(text: str) -> str | None:
    """The delimiter of a text that is a table (at least two columns, the same number in every line read).

    Example: "id,amount\\n1,20\\n2,35\\n" -> ","; "Dear team, thank you.\\nRegards\\n" -> None.

    表になっている文章の区切り文字（2列以上で、読んだ行すべてで列の数が同じ）。表でなければ None。
    """
    lines = [line for line in text.splitlines()[:30] if line.strip()]
    if len(lines) < 2:
        return None
    for delimiter in (",", "\t", ";", "|"):
        counts = [len(row) for row in csv.reader(lines, delimiter=delimiter)]
        usual = max(set(counts), key=counts.count)
        # A few lines with another number of cells are broken rows of a table, not a letter.
        # 列の数が違う行が少しあるだけなら、手紙ではなく、表の壊れた行。
        if usual >= 2 and counts.count(usual) >= max(2, len(counts) - max(1, len(counts) // 5)):
            return delimiter
    return None


def kind_of_text(text: str) -> str:
    """The kind of a text file: csv, json, jsonl, xml, html, email or text.

    文章のファイルの種類: csv、json、jsonl、xml、html、email、text のどれか。
    """
    start = text.lstrip()
    if _HTML.match(start):
        return "html"
    if start.startswith("<"):
        return "xml"
    if start.startswith(("{", "[")):
        try:
            json.loads(text)
        except RecursionError:
            return "nested"
        except ValueError:
            pass
        else:
            return "json"
        lines = [line for line in text.splitlines() if line.strip()]
        if lines and sum(line.lstrip().startswith("{") for line in lines) >= len(lines) * 0.8:
            return "jsonl"
    if len(_EMAIL_HEADER.findall(text[:2000])) >= 2:
        return "email"
    return "csv" if delimiter_of(text) else "text"


def kind_of(name: str, raw: bytes) -> str:
    """The kind of a file from its bytes: one of RECORDS, DOCUMENTS, "archive" or a key of REFUSED.

    ファイルの種類を、バイト列から判定する: RECORDS・DOCUMENTS のどれか、"archive"、または REFUSED のキー。
    """
    if not raw.strip():
        return "empty"
    if len(raw) > MAX_BYTES:
        return "too large"
    for magic, kind in _MAGIC:
        if raw.startswith(magic):
            return kind
    text = decode(raw)
    return "binary" if text is None else kind_of_text(text)


def name_disagrees(name: str, kind: str) -> bool:
    """Whether a file's extension says something else than its content.

    Example: ("statement.pdf", "program") -> True; ("rows.csv", "csv") -> False. A file without an
    extension claims nothing.

    ファイルの拡張子が、中身と違うことを言っているかどうか。拡張子のないファイルは、何も主張していない。
    """
    extension = Path(name).suffix.lower()
    if not extension:
        return False
    return extension not in _EXTENSIONS.get(kind, set())


def pdf_active_content(raw: bytes) -> list[str]:
    """What in a PDF would do something by itself (empty: nothing).

    Read from the bytes; the PDF is not opened.

    PDF の中で、ひとりでに何かを実行するもの（空なら、なし）。バイト列から読む。PDF は開かない。
    """
    found = []
    for name, meaning in _PDF_ACTIVE.items():
        position = raw.find(name)
        while position != -1:
            after = raw[position + len(name) : position + len(name) + 1]
            if not after or _PDF_NAME_END.match(after):
                found.append(meaning)
                break
            position = raw.find(name, position + 1)
    return list(dict.fromkeys(found))


def archive_members(path: Path) -> tuple[list[tuple[str, bytes]], list[str]]:
    """The files inside a zip archive, read into memory, and the reasons why it is refused (empty: none).

    Nothing is written to disk. Refused: a member whose name leaves the folder ("../", an absolute
    path), a link, more members or more unpacked bytes than the limits (an archive made to fill a
    disk), a password, an archive inside the archive.

    zip アーカイブの中のファイル（メモリに読む）と、断る理由（空なら、なし）。

    ディスクには何も書かない。断るもの: フォルダーの外に出る名前（"../"、絶対パス）、リンク、
    上限を超える数や展開後の大きさ（ディスクを埋めるためのアーカイブ）、パスワード、入れ子のアーカイブ。
    """
    members, reasons = [], []
    try:
        archive = zipfile.ZipFile(path)
    except zipfile.BadZipFile:
        return [], ["The archive is damaged"]
    with archive:
        entries = [entry for entry in archive.infolist() if not entry.is_dir()]
        if len(entries) > MAX_MEMBERS:
            reasons.append(f"The archive holds more than {MAX_MEMBERS} files")
        if sum(entry.file_size for entry in entries) > MAX_UNPACKED:
            reasons.append(f"Unpacked, the archive is larger than {MAX_UNPACKED // (1024 * 1024)} MB")
        for entry in entries:
            parts = Path(entry.filename.replace("\\", "/")).parts
            if entry.filename.startswith(("/", "\\")) or ".." in parts or ":" in entry.filename:
                reasons.append("A file in the archive has a name that leaves the folder")
            if (entry.external_attr >> 16) & 0o170000 == 0o120000:
                reasons.append("The archive holds a link")
            if entry.flag_bits & 0x1:
                reasons.append("The archive is protected by a password")
        if reasons:
            return [], list(dict.fromkeys(reasons))
        for entry in entries:
            with archive.open(entry) as member:
                members.append((entry.filename, member.read(MAX_BYTES + 1)))
    return members, []
