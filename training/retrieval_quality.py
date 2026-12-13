"""Evaluate search: does the right passage come back near the top?

    uv run python -m riskcopilot.retrieval index     # both indexes must be up to date
    uv run python -m training.retrieval_quality

Three sets of questions, each asked three ways (keyword search alone, vector search alone, and the
hybrid of the two that the application uses):

1. Policy questions (training/retrieval_questions.json): 41 questions an analyst might ask, worded
   differently from the policies, each with the policy that answers it and the section of that
   policy. Where two policies or two sections state the answer, both count. Two things are
   measured: whether the right policy comes back ("policy_questions") and, stricter, whether
   the right section does ("policy_sections"). They are asked twice: among the policies only (how
   the copilot asks),
   and among everything indexed, where about 10,000 complaints compete for the top places.
2. Evidence questions: for every dispute with at least three documents, "find the delivery proof"
   and its like, asked inside that dispute. The right answer is the document the merchant
   declared as that type.

3. Token questions: "complaints that mention EML_..." for 100 email tokens found in complaint
   texts, among all complaints. The right answer is a complaint whose text holds that token. This
   is the search by an exact reference that keyword search exists for: the embedding model never
   sees a token (it reads "[email]").

Reported per way of searching: the share of questions whose answer is the first hit, in the
first three and in the first five, and the mean reciprocal rank (1 for first place, 1/2 for
second, ... averaged). The command fails when the hybrid search puts the answer in the first
three for fewer than 90% of the policy questions.

検索を評価する: 正しい箇所が、上のほうに返ってくるか。

3組の質問を、それぞれ3通りに尋ねる（キーワード検索だけ、ベクトル検索だけ、アプリが使うハイブリッド）:

1. ポリシーの質問（training/retrieval_questions.json）: アナリストが尋ねそうな 41 問。ポリシーとは違う
   言い回しで書き、答えになるポリシーと、その中の節を付けてある。2つのポリシーや節に答えがあるものは、
   どちらでも正解。測るものは2つ: 正しいポリシーが返るか（"policy_questions"）と、より厳しく、
   正しい節が返るか（"policy_sections"）。
   ポリシーだけの中から探す場合（コパイロットの尋ね方）と、索引したものすべての中から探す場合
   （約 1 万件の苦情が上位を争う）の2回尋ねる。
2. 証拠の質問: 文書が3つ以上ある異議すべてについて、「配達の証明を探して」などを、その異議の中で尋ねる。
   正解は、加盟店がその種類として申告した文書。

3. トークンの質問: 苦情の本文に出てくるメールのトークン 100 個について、"complaints that mention EML_..."
   を、すべての苦情の中で尋ねる。正解は、本文にそのトークンがある苦情。キーワード検索が受け持つ
   「正確な参照での検索」にあたる: embedding のモデルは、トークンを見ない（"[email]" と読む）。

検索の仕方ごとに報告するもの: 答えが1位にある質問の割合、3位以内、5位以内、そして順位の逆数の平均
（1位なら 1、2位なら 1/2、…の平均）。ハイブリッド検索で、ポリシーの質問の答えが3位以内に入る割合が
90% を下回ったら、コマンドは失敗で終わる。
"""

import argparse
import json
import sys
from pathlib import Path

import psycopg

from riskcopilot.config import get_settings
from riskcopilot.db.connection import app_conninfo
from riskcopilot.retrieval.__main__ import build
from riskcopilot.retrieval.chunking import CASE_WORK, STAFF
from riskcopilot.retrieval.embedding import Embedder
from riskcopilot.retrieval.search import CANDIDATES, keyword_search, merge
from riskcopilot.retrieval.vectors import VectorIndex

TARGET_TOP3 = 0.90
DEPTH = 10
TOKEN_QUESTIONS = 100
EVIDENCE_QUESTIONS = {
    "order_confirmation": "the confirmation of the order with the items and the amount charged",
    "delivery_proof": "proof that the order was delivered to the customer",
    "customer_history": "the customer's account record with earlier orders",
    "merchant_notes": "the merchant's support notes about this order",
}


def rankings(
    connection: psycopg.Connection, index: VectorIndex, embedder: Embedder, question: str, filters: dict
) -> dict[str, list[str]]:
    """The chunk IDs each way of searching returns for one question, best first.

    1つの質問に対して、検索の仕方ごとに返ってくるチャンクの ID を、良い順に返す。
    """
    by_keyword = keyword_search(connection, question, filters, CANDIDATES)
    by_vector = index.search(embedder.embed([question])[0], **filters, limit=CANDIDATES)
    hybrid = [chunk_id for chunk_id, _ in merge(question, by_keyword, by_vector, DEPTH)]
    return {"keyword": by_keyword[:DEPTH], "vector": by_vector[:DEPTH], "hybrid": hybrid}


def first_position(chunk_ids: list[str], expected: set[str]) -> int | None:
    """The position (1 = first) of the first chunk that belongs to an expected document, or None.

    Example: (["policy:POL-003#1", "policy:POL-007#2"], {"policy:POL-007"}) -> 2.

    期待する文書に属する最初のチャンクの順位（1 が先頭）。なければ None。
    """
    for position, chunk_id in enumerate(chunk_ids, start=1):
        if chunk_id.split("#")[0] in expected:
            return position
    return None


def summarise(positions: list[int | None]) -> dict:
    """Turn the positions of the right answers into the reported measures.

    正解の順位の一覧を、報告する指標にする。
    """
    total = len(positions)
    measures = {"questions": total}
    for depth in (1, 3, 5):
        found = sum(1 for position in positions if position is not None and position <= depth)
        measures[f"top{depth}"] = round(found / total, 4) if total else None
    reciprocal = sum(1 / position for position in positions if position is not None)
    return measures | {"mean_reciprocal_rank": round(reciprocal / total, 4) if total else None}


def evaluate(
    connection: psycopg.Connection, index: VectorIndex, embedder: Embedder, questions: list[dict]
) -> dict:
    """Ask every question every way and summarise. Out: the report as a dict.

    すべての質問を、すべての仕方で尋ね、まとめる。出力: レポートの辞書。
    """
    scopes = {
        "policy_questions_among_policies": {"audiences": [STAFF], "kinds": ["policy"]},
        "policy_questions_among_everything": {"audiences": [STAFF, CASE_WORK], "kinds": None},
    }
    section_of = {
        chunk_id: (doc_id, section)
        for chunk_id, doc_id, section in connection.execute(
            "SELECT chunk_id, doc_id, section FROM chunks WHERE kind = 'policy'"
        )
    }
    report, missed = {}, []
    for name, scope in scopes.items():
        filters = scope | {"dispute_id": None, "merchant_id": None}
        positions = {"keyword": [], "vector": [], "hybrid": []}
        sections = {"keyword": [], "vector": [], "hybrid": []}
        for item in questions:
            found = rankings(connection, index, embedder, item["question"], filters)
            wanted = {tuple(pair) for pair in item["sections"]}
            for way, chunk_ids in found.items():
                positions[way].append(first_position(chunk_ids, set(item["expected"])))
                right = [
                    n for n, chunk_id in enumerate(chunk_ids, start=1) if section_of.get(chunk_id) in wanted
                ]
                sections[way].append(right[0] if right else None)
            if name.endswith("policies") and (sections["hybrid"][-1] or DEPTH) > 3:
                missed.append({"question": item["question"], "hybrid_top3": found["hybrid"][:3]})
        report[name] = {way: summarise(found) for way, found in positions.items()}
        report[name.replace("policy_questions", "policy_sections")] = {
            way: summarise(found) for way, found in sections.items()
        }

    positions = {"keyword": [], "vector": [], "hybrid": []}
    packs = connection.execute(
        "SELECT dispute_id, array_agg(doc_id ORDER BY doc_id), array_agg(declared_type ORDER BY doc_id) "
        "FROM documents WHERE kind = 'evidence' AND extraction <> 'unreadable' "
        "GROUP BY dispute_id HAVING count(*) >= 3 ORDER BY dispute_id"
    ).fetchall()
    for dispute_id, doc_ids, types in packs:
        filters = {
            "audiences": [CASE_WORK],
            "kinds": ["evidence"],
            "dispute_id": dispute_id,
            "merchant_id": None,
        }
        for doc_id, declared_type in zip(doc_ids, types, strict=True):
            found = rankings(connection, index, embedder, EVIDENCE_QUESTIONS[declared_type], filters)
            for way, chunk_ids in found.items():
                positions[way].append(first_position(chunk_ids, {doc_id}))
    report["evidence_questions_inside_a_dispute"] = {
        way: summarise(found) for way, found in positions.items()
    }

    positions = {"keyword": [], "vector": [], "hybrid": []}
    tokens = connection.execute(
        "SELECT token, array_agg(DISTINCT doc_id) FROM ("
        "  SELECT doc_id, (regexp_matches(body, 'EML_[a-z2-7]{16}', 'g'))[1] AS token"
        "  FROM documents WHERE kind = 'complaint') AS mentions "
        "GROUP BY token ORDER BY md5(token) LIMIT %s",
        (TOKEN_QUESTIONS,),
    ).fetchall()
    filters = {"audiences": [CASE_WORK], "kinds": ["complaint"], "dispute_id": None, "merchant_id": None}
    for token, doc_ids in tokens:
        found = rankings(connection, index, embedder, f"complaints that mention {token}", filters)
        for way, chunk_ids in found.items():
            positions[way].append(first_position(chunk_ids, set(doc_ids)))
    report["token_questions_among_complaints"] = {way: summarise(found) for way, found in positions.items()}

    top3 = report["policy_questions_among_policies"]["hybrid"]["top3"]
    return report | {
        "embedding_model": embedder.name,
        "target_top3": TARGET_TOP3,
        "target_met": top3 >= TARGET_TOP3,
        "policy_sections_not_in_hybrid_top3": missed,
    }


def main() -> int:
    """Command-line entry point: evaluate, write the report, print it. Returns 1 below the target.

    コマンドラインの入口: 評価し、レポートを書き、表示する。目標を下回ったら 1 を返す。
    """
    parser = argparse.ArgumentParser(description="Evaluate search against questions with known answers.")
    parser.add_argument("--questions", type=Path, default=Path("training/retrieval_questions.json"))
    parser.add_argument("--report-out", type=Path, default=Path("docs/evidence/retrieval-quality.json"))
    args = parser.parse_args()
    settings = get_settings()
    index, embedder = build(settings)
    questions = json.loads(args.questions.read_text(encoding="utf-8"))
    with psycopg.connect(app_conninfo(settings)) as connection:
        report = evaluate(connection, index, embedder, questions)
    args.report_out.parent.mkdir(parents=True, exist_ok=True)
    args.report_out.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(report, indent=2))
    top3 = report["policy_questions_among_policies"]["hybrid"]["top3"]
    if not report["target_met"]:
        print(f"FAIL: hybrid top-3 {top3} is below the target of {TARGET_TOP3}")
        return 1
    print(f"PASS: hybrid top-3 {top3} >= {TARGET_TOP3}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
