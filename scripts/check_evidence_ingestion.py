#!/usr/bin/env python3
"""Check what ingestion stored for the merchant evidence against what is printed in each file.

    make ingest
    uv run python scripts/check_evidence_ingestion.py

For every evidence file the generator recorded the printed words (labels/evidence_text.jsonl), so
the sensitive values written in it are known. The script reads the stored, protected body of each
document from the database and counts:

  left        the value is still there, character for character
  part left   for a name, one of its words is still there
  near        something very close to the value is still there (similarity of 0.75 or more).
              This matters for OCR, which changes a character or adds a space: the damaged value
              is no longer equal to the original but still gives it away.

It also reports how well each scan was read. Counts only are written to docs/evidence/.

取り込みが加盟店の証拠について保存したものを、各ファイルに印刷されている内容と突き合わせる。

生成器は、証拠のファイルごとに、印刷した言葉を記録している（labels/evidence_text.jsonl）。
だから、そこに書かれている機密の値が分かる。このスクリプトは、各文書の保存された（保護したあとの）
本文をデータベースから読み、次を数える:

  left        値が、一字一句そのまま残っている
  part left   氏名の1語が残っている
  near        値にとても近いものが残っている（一致度 0.75 以上）。OCR にとって重要。
              OCR は1文字を変えたり空白を足したりするので、壊れた値は元と等しくないが、
              それでも元の値が分かってしまう

スキャンがどれだけ正しく読めたかも報告する。件数だけを docs/evidence/ に書き出す。
"""

import collections
import difflib
import json
import re
import sys
from pathlib import Path

import psycopg

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

from measure_text_protection import load_texts  # noqa: E402
from riskcopilot.config import get_settings  # noqa: E402
from riskcopilot.db.connection import owner_conninfo  # noqa: E402

NEAR = 0.75


def closest(value: str, body: str) -> float:
    """The best similarity between `value` and any stretch of `body` of the same length.

    `value` と、`body` の中の同じ長さの部分との、いちばん高い一致度。
    """
    size = len(value)
    return max(
        (
            difflib.SequenceMatcher(None, value, body[i : i + size]).ratio()
            for i in range(max(1, len(body) - size))
        ),
        default=0.0,
    )


def main() -> None:
    """Read the stored evidence documents, compare them with the known values and report the counts.

    保存された証拠の文書を読み、分かっている値と比べ、件数を報告する。
    """
    data = Path("data/generated")
    items = [item for item in load_texts(data) if item["source"] == "evidence"]
    with psycopg.connect(owner_conninfo(get_settings())) as connection:
        stored = {
            row[0]: (row[1], row[2])
            for row in connection.execute(
                "SELECT source_id, body, extraction FROM documents WHERE kind = 'evidence'"
            )
        }
    counts: dict = collections.defaultdict(lambda: collections.Counter())
    reading = []
    for item in items:
        body, extraction = stored[item["file_name"].split(".")[0]]
        if extraction == "ocr":
            printed, read = " ".join(item["text"].split()), " ".join(body.split())
            reading.append(round(difflib.SequenceMatcher(None, printed[:400], read[:400]).ratio(), 3))
        for kind, value in item["truth"]:
            tally = counts[f"{extraction}:{kind}"]
            tally["present"] += 1
            whole = value in body
            words = [w for w in value.split() if len(w) >= 3] if kind == "NAME" else []
            tally["left"] += whole
            tally["part_left"] += whole or any(re.search(rf"\b{re.escape(w)}\b", body) for w in words)
            tally["near"] += closest(value, body) >= NEAR
    print("| how read : kind | present | left | part left | near |")
    print("|---|---|---|---|---|")
    for key in sorted(counts):
        c = counts[key]
        print(f"| {key} | {c['present']} | {c['left']} | {c['part_left']} | {c['near']} |")
    total = {name: sum(c[name] for c in counts.values()) for name in ("present", "left", "part_left", "near")}
    print(f"\ntotal: {total}")
    print(f"documents: {dict(collections.Counter(extraction for _, extraction in stored.values()))}")
    out = Path("docs/evidence/evidence-ingestion-check.json")
    out.write_text(
        json.dumps({"total": total, "by_kind": {k: dict(v) for k, v in counts.items()}}, indent=2) + "\n"
    )
    print(f"saved {out}")


if __name__ == "__main__":
    main()
