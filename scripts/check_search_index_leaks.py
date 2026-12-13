"""Leak check of the search indexes on the full dataset (sink 2: embeddings and the vector store).

    make index                                   # both indexes must be up to date
    uv run python scripts/check_search_index_leaks.py

Everything that search stores or computes from is read back and searched:

    chunks             the title, section and text of every chunk in PostgreSQL
    embedding inputs   the exact text handed to the embedding model for every chunk
    vector store       the ID and the payload of every point in Qdrant

for three things: each of the planted sensitive values (data/generated/canaries.json), anything
shaped like a valid card number, and any other shape of sensitive data that the protection layer
recognises. The result is written to docs/evidence/search-index-leak-check.json. The command
fails if anything is found, or if the two indexes are out of step.

全量のデータセットでの、検索の索引の漏えい検査（出口2: embedding とベクトルストア）。

検索が保存するもの、計算のもとにするものを、すべて読み戻して調べる: PostgreSQL のすべてのチャンクの
題名・節の名前・本文、embedding のモデルに渡す文章そのもの、Qdrant のすべての点の ID と付属の情報。

探すものは3つ: 仕込んだ機密値のそれぞれ（data/generated/canaries.json）、有効なカード番号の形をしたもの、
保護の層が見分ける、そのほかの機密のデータの形。結果は docs/evidence/search-index-leak-check.json に書く。
何か見つかるか、2つの索引がずれていたら、コマンドは失敗で終わる。
"""

import argparse
import json
import sys
from pathlib import Path

import psycopg

from riskcopilot.config import get_settings
from riskcopilot.db.connection import app_conninfo
from riskcopilot.protection.text import CARD_NUMBER, is_luhn_valid, remaining_shapes
from riskcopilot.retrieval.__main__ import build
from riskcopilot.retrieval.chunking import for_embedding
from riskcopilot.retrieval.indexer import status


def findings(name: str, text: str, canaries: list[str]) -> dict:
    """Search one body of text for planted values, card numbers and other shapes. Out: the counts.

    文章のかたまり1つから、仕込んだ値、カード番号、そのほかの形を探す。出力: それぞれの件数。
    """
    cards = sum(1 for match in CARD_NUMBER.finditer(text) if is_luhn_valid(match.group()))
    return {
        "where": name,
        "characters": len(text),
        "planted_values_found": sum(1 for value in canaries if value in text),
        "card_number_shapes": cards,
    }


def main() -> int:
    """Command-line entry point: read everything back, search it, write the report. Returns 1 on a finding.

    コマンドラインの入口: すべてを読み戻し、調べ、レポートを書く。何か見つかったら 1 を返す。
    """
    parser = argparse.ArgumentParser(description="Search the search indexes for sensitive values.")
    parser.add_argument("--canaries", type=Path, default=Path("data/generated/canaries.json"))
    parser.add_argument("--report-out", type=Path, default=Path("docs/evidence/search-index-leak-check.json"))
    args = parser.parse_args()
    canaries = [canary["value"] for canary in json.loads(args.canaries.read_text(encoding="utf-8"))]
    settings = get_settings()
    index, _ = build(settings)
    with psycopg.connect(app_conninfo(settings)) as connection:
        rows = connection.execute("SELECT chunk_id, title, section, text FROM chunks").fetchall()
        in_step = status(connection, index)
    points, offset = [], None
    while True:
        page, offset = index.client.scroll(
            index.collection, limit=2000, offset=offset, with_payload=True, with_vectors=False
        )
        points += [[str(point.id), point.payload] for point in page]
        if offset is None:
            break
    payload_keys = sorted({key for _, payload in points for key in payload})
    other_shapes = sum(
        1 for _, title, section, text in rows if remaining_shapes(f"{title}\n{section}\n{text}")
    )
    sinks = [
        findings("chunks", "\n".join("\n".join(row) for row in rows), canaries),
        findings("embedding_inputs", "\n".join(for_embedding(*row[1:]) for row in rows), canaries),
        findings("vector_store_ids_and_payloads", json.dumps(points), canaries),
    ]
    clean = (
        all(sink["planted_values_found"] == 0 and sink["card_number_shapes"] == 0 for sink in sinks)
        and other_shapes == 0
        and in_step.get("in_sync") is True
        and "text" not in payload_keys
    )
    report = {
        "planted_values_searched_for": len(canaries),
        "chunks": len(rows),
        "points_in_vector_store": len(points),
        "indexes_in_step": in_step.get("in_sync"),
        "vector_store_payload_fields": payload_keys,
        "sinks": sinks,
        "chunks_with_another_shape_of_sensitive_data": other_shapes,
        "clean": clean,
    }
    args.report_out.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(report, indent=2))
    print("PASS: nothing sensitive in the search indexes" if clean else "FAIL: see the report")
    return 0 if clean else 1


if __name__ == "__main__":
    sys.exit(main())
