"""Read what was handed over, run the checks, and say what would be stopped.

渡されたものを読み、確認をかけ、何を止めるかを言う。
"""

import csv
import email
import io
import json
import tempfile
from collections import Counter
from dataclasses import dataclass, field
from datetime import UTC, datetime
from email import policy
from pathlib import Path

from defusedxml import ElementTree as SafeET
from defusedxml.common import DefusedXmlException

from riskcopilot.ingestion.documents import image_text, pdf_text
from riskcopilot.inspection import kinds
from riskcopilot.inspection.checks import PROTECTED, STOPPED, Finding, amount, check_row, check_text, moment
from riskcopilot.inspection.columns import NEEDED, match
from riskcopilot.inspection.patterns import SUSPECTED, Payment, is_declined, suspected
from riskcopilot.protection.records import flatten

MEANINGS = STOPPED | PROTECTED | SUSPECTED
# How many row numbers a line of the report names before it says "and more".
# 報告の1行が、「ほか」と言う前に挙げる行番号の数。
ROWS_NAMED = 6


@dataclass
class FileReport:
    """What the inspection found in one file.

    `verdict`: "refused" (the whole file stays out, for `reasons`), "stopped" (rows of it, or the
    document, stay out), or "clean". Counts are of rows; a document counts as one row.

    1つのファイルについて、調べて分かったこと。
    `verdict`: "refused"（ファイルごと入れない。理由は `reasons`）、"stopped"（一部の行、または文書を
    入れない）、"clean"。件数は行の数。文書は 1 行として数える。
    """

    name: str
    kind: str
    verdict: str = "clean"
    reasons: list[str] = field(default_factory=list)
    rows: int = 0
    stopped_rows: int = 0
    suspected_rows: int = 0
    mapping: dict[str, str] = field(default_factory=dict)
    unmapped: list[str] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)
    findings: list[Finding] = field(default_factory=list)

    def by_code(self, level: str) -> dict[str, list[int | None]]:
        """The rows of every code at one level, most frequent code first.

        ある level の、コードごとの行。多い順。
        """
        rows: dict[str, list[int | None]] = {}
        for finding in self.findings:
            if finding.level == level and finding.row not in rows.setdefault(finding.code, []):
                rows[finding.code].append(finding.row)
        return dict(sorted(rows.items(), key=lambda item: -len(item[1])))

    def as_dict(self) -> dict:
        """The report as plain data, for a JSON file. / 報告を、JSON に書ける素のデータにする。"""
        return {
            "name": self.name,
            "kind": self.kind,
            "verdict": self.verdict,
            "reasons": self.reasons,
            "rows": self.rows,
            "rows_stopped": self.stopped_rows,
            "rows_that_would_enter": self.rows - self.stopped_rows if self.verdict != "refused" else 0,
            "rows_suspected_of_fraud": self.suspected_rows,
            "columns_understood": self.mapping,
            "columns_not_understood": self.unmapped,
            "notes": self.notes,
            **{
                level: {
                    code: {"meaning": MEANINGS[code], "count": len(rows), "rows": [r for r in rows if r][:50]}
                    for code, rows in self.by_code(level).items()
                }
                for level in ("stopped", "protected", "suspected")
            },
        }


def _refused(name: str, kind: str, *reasons: str) -> FileReport:
    """A report for a file that stays out as a whole. / ファイルごと入れない場合の報告。"""
    return FileReport(name, kind, "refused", list(reasons))


def records_of(kind: str, text: str) -> tuple[list[str], list[tuple[dict[str, str], bool]]]:
    """The records of a table-like text.

    Out: the column names, and per record its values and whether it is whole.

    A record that is not whole (a line that is not JSON, a row with another number of values) is
    kept, with what could be read of it, so that it is counted and stopped.

    表のような文章のレコード。出力: 列の名前と、レコードごとの「値」と「欠けていないか」。
    欠けたレコード（JSON でない行、値の数が違う行）も、読めた範囲で残す。数えて、止めるため。
    """
    if kind == "csv":
        rows = list(csv.reader(io.StringIO(text), delimiter=kinds.delimiter_of(text) or ","))
        rows = [row for row in rows if any(cell.strip() for cell in row)]
        header = [name.strip() for name in rows[0]]
        width = len(header)
        return header, [
            (
                {name: (row[index] if index < len(row) else "") for index, name in enumerate(header)}
                | {f"(extra {index + 1})": value for index, value in enumerate(row[width:])},
                len(row) == width,
            )
            for row in rows[1:]
        ]
    if kind == "xml":
        records = []
        for item in SafeET.fromstring(text):
            record = {child.tag: (child.text or "").strip() for child in item}
            for child in item:
                record.update({f"{child.tag}@{name}": value for name, value in child.attrib.items()})
            records.append((record | dict(item.attrib), True))
    else:
        if kind == "json":
            data = json.loads(text)
            if isinstance(data, dict):
                lists = [value for value in data.values() if isinstance(value, list) and value]
                data = lists[0] if lists else [data]
            parsed = [(item, True) for item in data]
        else:
            parsed = []
            for line in (line for line in text.splitlines() if line.strip()):
                try:
                    parsed.append((json.loads(line), True))
                except ValueError:
                    parsed.append(({"(line)": line}, False))
        records = [
            ({name: "" if value is None else str(value) for name, value in flatten(item).items()}, whole)
            if isinstance(item, dict)
            else ({"(value)": str(item)}, False)
            for item, whole in parsed
        ]
    header = list(dict.fromkeys(name for record, _ in records for name in record))
    return header, records


def _inspect_records(report: FileReport, text: str, now: datetime) -> None:
    """Fill a report for a file of records: columns, rows stopped, what is protected, suspected fraud.

    レコードのファイルの報告を埋める: 列、止めた行、保護するもの、不正の疑い。
    """
    header, records = records_of(report.kind, text)
    report.mapping, report.unmapped = match(header)
    report.rows = len(records)
    seen: set[str] = set()
    payments = []
    for number, (row, whole) in enumerate(records, start=1):
        found = check_row(number, row, report.mapping, seen, now)
        if not whole:
            found.append(Finding("BROKEN" if report.kind == "jsonl" else "COLUMNS", "stopped", number))
        report.findings += found
        if any(finding.level == "stopped" for finding in found):
            report.stopped_rows += 1
            continue

        def value(name: str, row: dict[str, str] = row) -> str | None:
            """The row's value for one of our fields, or None. / 行の、ある項目の値。なければ None。"""
            return (row.get(report.mapping[name], "").strip() or None) if name in report.mapping else None

        payments.append(
            Payment(
                number, value("card") or value("customer"), moment(value("timestamp") or ""),
                amount(value("amount") or ""), value("merchant"), value("device"), value("ip"),
                value("customer"), is_declined(value("status") or ""),
            )
        )  # fmt: skip
    missing = [name for name in NEEDED if name not in report.mapping]
    if missing:
        report.notes.append(
            "No column was recognised for: "
            + ", ".join(missing)
            + ". The security checks ran on every column."
        )
    fraud = suspected(payments)
    report.findings += fraud
    report.suspected_rows = len({finding.row for finding in fraud})
    report.verdict = "stopped" if report.stopped_rows else "clean"


def _document_text(report: FileReport, raw: bytes) -> str | None:
    """The text of a document, or None when it is refused or cannot be read (the report says which).

    文書の文章。断る場合や読めない場合は None（どちらなのかは、報告に書く）。
    """
    if report.kind in ("text", "email"):
        text = kinds.decode(raw) or ""
        if report.kind == "email":
            message = email.message_from_string(text, policy=policy.default)
            body = message.get_body(preferencelist=("plain", "html"))
            attachments = sum(1 for _ in message.iter_attachments())
            if attachments:
                report.notes.append(f"{attachments} attachment(s) were not opened")
            text = f"{message.get('Subject', '')}\n{body.get_content() if body else ''}"
        return text
    if report.kind == "pdf" and (active := kinds.pdf_active_content(raw)):
        report.verdict, report.reasons = "refused", [f"The PDF holds {what}" for what in active]
        return None
    with tempfile.NamedTemporaryFile(suffix=".pdf" if report.kind == "pdf" else ".img") as copy:
        copy.write(raw)
        copy.flush()
        try:
            text = pdf_text(Path(copy.name)) if report.kind == "pdf" else image_text(Path(copy.name))
        except Exception:  # noqa: BLE001 - whatever a damaged file makes a reader raise, the answer is the same
            report.verdict, report.reasons = "refused", ["The file is damaged: it cannot be read"]
            return None
    if text is None:
        report.notes.append("The image was not read: no text recognition (Tesseract) on this machine")
    return text


def inspect_bytes(name: str, raw: bytes, now: datetime | None = None) -> FileReport:
    """Inspect one file given as bytes. Out: its report. Nothing is run and nothing is stored.

    ファイル1つを、バイト列で受け取って調べる。出力: 報告。何も実行しないし、何も保存しない。
    """
    now = now or datetime.now(UTC)
    kind = kinds.kind_of(name, raw)
    if kind in kinds.REFUSED:
        refused = _refused(name, kind, kinds.REFUSED[kind])
        if Path(name).suffix and kind in ("program", "binary", "compressed", "html"):
            refused.reasons.append(f"The name says {Path(name).suffix}; the content says otherwise")
        return refused
    if kind == "archive":
        return _refused(name, kind, "An archive inside an archive is not opened")
    report = FileReport(name, kind)
    if kinds.name_disagrees(name, kind):
        report.notes.append(f"The name says {Path(name).suffix}; the content is {kind}")
    if kind in kinds.RECORDS:
        try:
            _inspect_records(report, kinds.decode(raw) or "", now)
        except DefusedXmlException:
            return _refused(
                name, kind, "The XML defines entities, the means of an expansion or file-reading attack"
            )
        except RecursionError:
            return _refused(name, kind, kinds.REFUSED["nested"])
        except (ValueError, IndexError, SafeET.ParseError):
            return _refused(name, kind, f"The file is damaged: it cannot be read as {kind}")
        return report
    text = _document_text(report, raw)
    if report.verdict == "refused":
        return report
    report.rows = 1
    report.findings = check_text(text or "")
    if any(finding.level == "stopped" for finding in report.findings):
        report.verdict, report.stopped_rows = "stopped", 1
    return report


def inspect(path: Path, now: datetime | None = None) -> list[FileReport]:
    """Inspect a file, every file of a folder, or every file of a zip archive. Out: one report per file.

    ファイル1つ、フォルダーの中の全ファイル、または zip アーカイブの中の全ファイルを調べる。
    出力: ファイルごとの報告。
    """
    if path.is_dir():
        files = sorted(item for item in path.rglob("*") if item.is_file() and not item.name.startswith("."))
        return [report for item in files for report in inspect(item, now)]
    if path.is_symlink():
        return [_refused(path.name, "link", "A link is not followed")]
    if path.stat().st_size > kinds.MAX_BYTES:
        return [_refused(path.name, "too large", kinds.REFUSED["too large"])]
    raw = path.read_bytes()
    if kinds.kind_of(path.name, raw) != "archive":
        return [inspect_bytes(path.name, raw, now)]
    members, reasons = kinds.archive_members(path)
    if reasons:
        return [_refused(path.name, "archive", *reasons)]
    return [inspect_bytes(f"{path.name}/{name}", content, now) for name, content in members]


def _rows(rows: list[int | None]) -> str:
    """Row numbers for a line of the report. Example: [3, 9, 14] -> "rows 3, 9, 14".

    報告の1行に出す行番号。
    """
    numbers = [str(row) for row in rows if row]
    if not numbers:
        return ""
    more = f" and {len(numbers) - ROWS_NAMED} more" if len(numbers) > ROWS_NAMED else ""
    return f"  rows {', '.join(numbers[:ROWS_NAMED])}{more}"


def render(reports: list[FileReport]) -> str:
    """The reports as text for a terminal: per file what was stopped and why, then one line for all.

    報告を、端末に出す文章にする: ファイルごとに、何をなぜ止めたか。最後に、全体の1行。
    """
    lines: list[str] = []
    for report in reports:
        unit = "row" if report.kind in kinds.RECORDS else "document"
        size = (
            ""
            if report.verdict == "refused"
            else f", {report.rows:,} {unit}{'s' if report.rows != 1 else ''}"
        )
        lines.append(f"{report.name}  ({report.kind}{size})")
        if report.verdict == "refused":
            lines += ["  REFUSED: the whole file stays out"] + [
                f"    - {reason}" for reason in report.reasons
            ]
        if report.mapping:
            understood = ", ".join(f"{name} <- {column}" for name, column in report.mapping.items())
            lines.append(f"  Columns understood: {understood}")
        if report.unmapped:
            lines.append(f"  Columns not understood (still checked): {', '.join(report.unmapped[:12])}")
        lines += [f"  Note: {note}" for note in report.notes]
        for level, title in (
            ("stopped", f"STOPPED: {report.stopped_rows:,} {unit}(s) stay out"),
            ("protected", "PROTECTED on admission"),
            ("suspected", f"SUSPECTED FRAUD: {report.suspected_rows:,} row(s)"),
        ):
            found = report.by_code(level)
            if found:
                lines.append(f"  {title}")
                lines += [
                    f"    {len(rows):>6,}  {MEANINGS[code]}{_rows(rows)}" for code, rows in found.items()
                ]
        if report.verdict != "refused" and report.kind in kinds.RECORDS:
            lines.append(f"  Would enter: {report.rows - report.stopped_rows:,} of {report.rows:,} rows")
        lines.append("")
    refused = sum(report.verdict == "refused" for report in reports)
    rows = sum(report.rows for report in reports if report.verdict != "refused")
    stopped = sum(report.stopped_rows for report in reports if report.verdict != "refused")
    fraud = sum(report.suspected_rows for report in reports)
    verdict = "STOPPED" if refused or stopped else "CLEAN"
    lines.append(
        f"Verdict: {verdict}. Files refused: {refused} of {len(reports)}. "
        f"Rows or documents stopped: {stopped:,} of {rows:,}. Rows suspected of fraud: {fraud:,}."
    )
    return "\n".join(lines)


def summary(reports: list[FileReport]) -> dict:
    """All reports as plain data, with the totals. / すべての報告を、合計つきの素のデータにする。"""
    whole = Counter(report.verdict for report in reports)
    return {
        "verdict": "stopped" if whole["refused"] or whole["stopped"] else "clean",
        "files": len(reports),
        "files_refused": whole["refused"],
        "files_with_rows_stopped": whole["stopped"],
        "rows_suspected_of_fraud": sum(report.suspected_rows for report in reports),
        "reports": [report.as_dict() for report in reports],
    }
