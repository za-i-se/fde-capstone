"""Compare ways of searching before settling on one: keyword rankings, ways to merge, and diversity.

    uv run python -m riskcopilot.retrieval index     # both indexes must be up to date
    uv run python -m training.retrieval_comparison

What is compared (the list was fixed before the first run):

    keyword ranking   pg_default      PostgreSQL's own ranking (ts_rank_cd), every word counted alike
                      idf_sql         the application's SQL: PostgreSQL's ranking x inverse document frequency
                      bm25            BM25 (k1 = 1.2, b = 0.75) over title, section and text
                      bm25_no_title   BM25 over section and text only
    merging           rrf             reciprocal rank fusion, k = 60, both rankings alike
                      rrf_vector_x2   the same, the vector ranking counted double
                      vector_first    the vector hits in their order, keyword hits fill the places left
    diversity         mmr             maximal marginal relevance (lambda = 0.7) on the merged list

Not compared: other embedding models, a reranking model, other chunk sizes.

How one is chosen (the rule was fixed before the first run), on the development questions only
(training/retrieval_questions.json):

    1. Keyword ranking: the highest mean reciprocal rank of the right section, averaged over the
       two scopes, when keyword search works alone. That is the quality of degraded mode.
    2. Merging, with that keyword ranking: the most questions with the right section among the
       first five hits when searching among the policies (five hits are what the language model
       is given); then the mean reciprocal rank there; then the first-five share among everything.
    3. Diversity is added only if it raises the first-five share without lowering the first-three.
    A tie goes to what the application already does.

The chosen combination and the one in use were then measured once on the held-out questions
(training/retrieval_questions_heldout.json), which nobody had looked at while choosing. The
chosen combination was to replace the one in use only if it was at least as good there
(first-five share among the policies, then the mean reciprocal rank); this, too, was fixed first.

What came of it (2026-12-13). The rule chose BM25 with "vector_first", and that combination met
the condition. It was not adopted, and the application keeps "idf_sql" with "rrf". The rule looked
at one scope only, and the held-out questions showed what it could not see: "vector_first" is in
effect vector search alone and loses to "rrf" whenever complaints compete for the places, and BM25
was behind "idf_sql" on the held-out questions when keyword search works alone. The held-out
questions were then looked at a second time, to report every combination on them; nothing was
chosen from that second look. This command now prints and stores all of it.

検索の方法を1つに決める前に、比べる: キーワードの順位付け、合わせ方、多様性。

比べるもの（最初に動かす前に、一覧を固定した）は、上の表のとおり: キーワードの順位付け4つ（PostgreSQL の
既定、アプリの SQL（PostgreSQL の順位 × IDF）、BM25、題名を除いた BM25）、合わせ方3つ（RRF、ベクトルを
2倍に数える RRF、ベクトルを先に並べてキーワードで埋める）、多様性（MMR）。
比べないもの: ほかの embedding のモデル、並べ直しのモデル、ほかのチャンクの大きさ。

選び方（これも、最初に動かす前に固定した）。使うのは、開発用の質問（training/retrieval_questions.json）だけ:

    1. キーワードの順位付け: キーワード検索だけで動かしたときの、「正しい節」の順位の逆数の平均
       （2つの範囲の平均）がいちばん高いもの。劣化モードの品質にあたる。
    2. 合わせ方（1 で選んだ順位付けと組み合わせて）: ポリシーの中から探したとき、正しい節が5位以内に入る
       質問がいちばん多いもの（LLM に渡すのが5件なので）。次に、そこでの順位の逆数の平均。
       次に、全部の中から探したときの5位以内の割合。
    3. 多様性は、3位以内の割合を下げずに、5位以内の割合を上げる場合だけ足す。
    同点なら、アプリがいま使っているものにする。

選んだ組み合わせと、いま使っている組み合わせを、封をした質問（training/retrieval_questions_heldout.json）で
1回だけ測った。封をした質問は、選んでいるあいだ、誰も見ていない。選んだ組み合わせを採用するのは、そこでも、
いまのものと同等以上のときだけ（ポリシーの中での5位以内の割合、次に順位の逆数の平均）と、これも先に固定した。

その結果（2026-12-13）。決まりが選んだのは BM25 と "vector_first" で、条件も満たした。それでも採用せず、
アプリは "idf_sql" と "rrf" のままにした。決まりは1つの範囲しか見ておらず、封をした質問が、決まりには
見えなかったことを示した: "vector_first" は実質ベクトル検索だけと同じで、苦情が上位を争うときは "rrf" に
負ける。BM25 は、キーワード検索だけで動かしたとき、封をした質問では "idf_sql" より下だった。
そのあと、封をした質問をもう一度見て、すべての組み合わせをそこで測った。この2回目からは、何も選んでいない。
このコマンドは、そのすべてを表示し、保存する。
"""

import argparse
import json
import math
import sys
from collections.abc import Sequence
from pathlib import Path

import numpy as np
import psycopg

from riskcopilot.config import get_settings
from riskcopilot.db.connection import app_conninfo
from riskcopilot.retrieval.__main__ import build
from riskcopilot.retrieval.chunking import CASE_WORK, STAFF
from riskcopilot.retrieval.search import CANDIDATES, RRF_K, fuse, keyword_search
from riskcopilot.retrieval.vectors import point_id
from training.retrieval_quality import TOKEN_QUESTIONS, summarise

KEYWORD_WAYS = ("pg_default", "idf_sql", "bm25", "bm25_no_title")
MERGE_WAYS = ("rrf", "rrf_vector_x2", "vector_first")
IN_USE = ("idf_sql", "rrf")
SCOPES = {
    "among_policies": {"audiences": [STAFF], "kinds": ["policy"], "dispute_id": None, "merchant_id": None},
    "among_everything": {
        "audiences": [STAFF, CASE_WORK], "kinds": None, "dispute_id": None, "merchant_id": None,
    },
}  # fmt: skip
MMR_LAMBDA = 0.7
_PG_DEFAULT_SQL = """
WITH question AS (
    SELECT NULLIF(replace(plainto_tsquery('english', %(question)s)::text, '&', '|'), '')::tsquery AS terms
)
SELECT chunk_id FROM chunks, question
WHERE search @@ question.terms AND audience = ANY(%(audiences)s)
  AND (%(kinds)s::text[] IS NULL OR kind = ANY(%(kinds)s))
ORDER BY ts_rank_cd(search, question.terms, 1) DESC, chunk_id
LIMIT %(limit)s
"""


class Bm25:
    """BM25 over the lexemes PostgreSQL made of each chunk, kept in memory for the comparison.

    A chunk's score for a question is the sum, over the question's words, of
    idf(word) x tf x (k1 + 1) / (tf + k1 x (1 - b + b x length / average length)).
    Unlike a plain count, a word that occurs ten times does not count ten times (k1), and a long
    chunk is not favoured for being long (b).

    PostgreSQL が各チャンクから作った語（lexeme）の上での BM25。比較のために、メモリに持つ。

    質問に対するチャンクの点数は、質問の語ごとの
    idf(語) × tf × (k1 + 1) / (tf + k1 × (1 - b + b × 長さ / 平均の長さ)) の合計。
    ただ数えるのと違い、10 回出てくる語を 10 倍には数えず（k1）、長いチャンクを長いというだけでは
    有利にしない（b）。
    """

    def __init__(
        self, chunks: Sequence[dict[str, int]], lengths: Sequence[int], k1: float = 1.2, b: float = 0.75
    ) -> None:
        """Build the index. In: per chunk, its words with how often each occurs, and its length in words.

        索引を作る。入力: チャンクごとの、語とその出現回数、そして長さ（語数）。
        """
        self.k1, self.b = k1, b
        self.lengths = np.array(lengths, dtype=float)
        self.average = float(self.lengths.mean()) if len(chunks) else 1.0
        postings: dict[str, tuple[list[int], list[int]]] = {}
        for number, words in enumerate(chunks):
            for word, count in words.items():
                where, counts = postings.setdefault(word, ([], []))
                where.append(number)
                counts.append(count)
        self.postings = {
            word: (np.array(where), np.array(counts, dtype=float))
            for word, (where, counts) in postings.items()
        }

    def scores(self, words: Sequence[str]) -> np.ndarray:
        """The score of every chunk for a question's words (0 for a chunk that holds none of them).

        質問の語に対する、すべてのチャンクの点数（どの語も持たないチャンクは 0）。
        """
        total = np.zeros(len(self.lengths))
        for word in set(words):
            if word not in self.postings:
                continue
            where, counts = self.postings[word]
            rarity = math.log(1 + (len(self.lengths) - len(where) + 0.5) / (len(where) + 0.5))
            length = 1 - self.b + self.b * self.lengths[where] / self.average
            total[where] += rarity * counts * (self.k1 + 1) / (counts + self.k1 * length)
        return total


def mmr(
    ranked: Sequence[tuple[str, float]], vectors: dict[str, np.ndarray], limit: int, trade: float = MMR_LAMBDA
) -> list[str]:
    """Pick `limit` items that are relevant and unlike each other (maximal marginal relevance).

    Each step takes the item with the highest trade x relevance - (1 - trade) x likeness to what
    was already picked. Relevance is the merged score divided by the best merged score; likeness
    is the cosine of the two vectors. Example: of two near-identical top hits, the second is passed
    over for a different one.

    関連があり、互いに似ていないものを `limit` 件選ぶ（maximal marginal relevance）。

    毎回、「trade × 関連の強さ − (1 − trade) × すでに選んだものとの近さ」がいちばん高いものを取る。
    関連の強さは、合わせた点数を、その最大で割ったもの。近さは、2つのベクトルのコサイン。
    例: ほとんど同じ上位2件があれば、2件目は飛ばして、別のものを取る。
    """
    best = max((score for _, score in ranked), default=1.0) or 1.0
    left = {item: score / best for item, score in ranked}
    picked: list[str] = []
    while left and len(picked) < limit:

        def gain(item: str) -> float:
            """What picking this item next is worth. / このものを次に選ぶ価値。"""
            alike = max((float(vectors[item] @ vectors[other]) for other in picked), default=0.0)
            return trade * left[item] - (1 - trade) * alike

        choice = max(sorted(left), key=gain)
        picked.append(choice)
        del left[choice]
    return picked


def merged(way: str, by_keyword: list[str], by_vector: list[str], limit: int) -> list[tuple[str, float]]:
    """Merge two rankings one of the compared ways. Out: (ID, score), best first.

    2つの順位表を、比べている方法の1つで合わせる。出力:（ID、点数）を、良い順に。
    """
    if way == "rrf":
        return fuse([by_keyword, by_vector], limit)
    if way == "rrf_vector_x2":
        return fuse([by_keyword, by_vector, by_vector], limit)
    ordered = [*by_vector, *(item for item in by_keyword if item not in set(by_vector))]
    return [(item, 1.0 / (RRF_K + place)) for place, item in enumerate(ordered[:limit], start=1)]


class Corpus:
    """Everything the comparison needs, loaded once: the chunks, both BM25 indexes and the searches.

    比較に必要なものすべて。一度だけ読み込む: チャンク、2つの BM25 の索引、検索。
    """

    def __init__(self, connection: psycopg.Connection, index, embedder) -> None:
        """Read every chunk with its words from PostgreSQL and build the BM25 indexes.

        すべてのチャンクを、語と一緒に PostgreSQL から読み、BM25 の索引を作る。
        """
        self.connection, self.index, self.embedder = connection, index, embedder
        rows = connection.execute(
            "SELECT c.chunk_id, c.doc_id, c.kind, c.section, "
            "cardinality(regexp_split_to_array("
            "  btrim(c.title || ' ' || c.section || ' ' || c.text), '\\s+')), "
            "array_agg(u.lexeme), "
            "array_agg(cardinality(u.positions)), "
            "array_agg(cardinality(array_remove(u.weights::text[], 'A'))) "
            "FROM chunks c, unnest(c.search) AS u GROUP BY c.chunk_id ORDER BY c.chunk_id"
        ).fetchall()
        self.ids = [row[0] for row in rows]
        self.section_of = {row[0]: (row[1], row[3]) for row in rows}
        self.is_policy = np.array([row[2] == "policy" for row in rows])
        lengths = [row[4] for row in rows]
        self.bm25 = Bm25([dict(zip(row[5], row[6], strict=True)) for row in rows], lengths)
        self.bm25_no_title = Bm25(
            [{word: count for word, count in zip(row[5], row[7], strict=True) if count} for row in rows],
            lengths,
        )

    def words(self, question: str) -> list[str]:
        """The words of a question as PostgreSQL stems them, without common words.

        質問の語。PostgreSQL が語幹にそろえ、ありふれた語を除いたもの。
        """
        return self.connection.execute(
            "SELECT tsvector_to_array(to_tsvector('english', %s))", (question,)
        ).fetchone()[0]

    def by_keyword(self, way: str, question: str, filters: dict) -> list[str]:
        """The keyword ranking of a question, one of the compared ways. Out: chunk IDs, best first.

        質問の、キーワードでの順位表。比べている方法の1つで作る。出力: チャンクの ID を、良い順に。
        """
        if way == "idf_sql":
            return keyword_search(self.connection, question, filters, CANDIDATES)
        if way == "pg_default":
            parameters = filters | {"question": question, "limit": CANDIDATES}
            return [row[0] for row in self.connection.execute(_PG_DEFAULT_SQL, parameters)]
        scores = (self.bm25 if way == "bm25" else self.bm25_no_title).scores(self.words(question))
        if filters["kinds"] == ["policy"]:
            scores = np.where(self.is_policy, scores, 0.0)
        order = np.argsort(-scores, kind="stable")[:CANDIDATES]
        return [self.ids[number] for number in order if scores[number] > 0]

    def by_vector(self, question: str, filters: dict) -> list[str]:
        """The vector ranking of a question, exactly as the application gets it.

        質問の、ベクトルでの順位表。アプリが得るものと、まったく同じ。
        """
        return self.index.search(self.embedder.embed([question])[0], **filters, limit=CANDIDATES)

    def vectors(self, chunk_ids: Sequence[str]) -> dict[str, np.ndarray]:
        """The stored vectors of some chunks, read back from Qdrant (for the diversity step).

        いくつかのチャンクの、保存してあるベクトル。Qdrant から読み戻す（多様性の段で使う）。
        """
        points = self.index.client.retrieve(
            self.index.collection, ids=[point_id(chunk_id) for chunk_id in chunk_ids], with_vectors=True
        )
        return {point.payload["chunk_id"]: np.array(point.vector) for point in points}


def place_of_section(chunk_ids: Sequence[str], wanted: set, section_of: dict) -> int | None:
    """The place (1 = first) of the first chunk that is one of the right sections, or None.

    正しい節にあたる最初のチャンクの順位（1 が先頭）。なければ None。
    """
    for place, chunk_id in enumerate(chunk_ids, start=1):
        if section_of.get(chunk_id) in wanted:
            return place
    return None


def measure(corpus: Corpus, questions: list[dict], combinations: Sequence[tuple[str, str]]) -> dict:
    """Ask every question every way. Out: per scope and way, the measures of the right section.

    Ways are "keyword:<ranking>", "vector" and "<ranking>+<merging>" (with "+mmr" for diversity).

    すべての質問を、すべての方法で尋ねる。出力: 範囲と方法ごとの、「正しい節」の指標。
    """
    report = {}
    for scope, filters in SCOPES.items():
        places: dict[str, list[int | None]] = {}
        for item in questions:
            wanted = {tuple(pair) for pair in item["sections"]}
            by_vector = corpus.by_vector(item["question"], filters)
            lists = {"vector": by_vector}
            rankings = {way: corpus.by_keyword(way, item["question"], filters) for way in KEYWORD_WAYS}
            for way, ranking in rankings.items():
                lists[f"keyword:{way}"] = ranking
            for keyword_way, merge_way in combinations:
                scored = merged(merge_way, rankings[keyword_way], by_vector, CANDIDATES)
                lists[f"{keyword_way}+{merge_way}"] = [chunk_id for chunk_id, _ in scored]
                top = scored[:15]
                lists[f"{keyword_way}+{merge_way}+mmr"] = mmr(top, corpus.vectors([c for c, _ in top]), 5)
            for way, chunk_ids in lists.items():
                places.setdefault(way, []).append(place_of_section(chunk_ids[:10], wanted, corpus.section_of))
        report[scope] = {way: summarise(found) for way, found in places.items()}
    return report


def token_questions(corpus: Corpus) -> dict:
    """How often each keyword ranking puts a complaint that holds a named token first.

    名指しされたトークンを持つ苦情を、それぞれのキーワードの順位付けが1位にする割合。
    """
    tokens = corpus.connection.execute(
        "SELECT token, array_agg(DISTINCT doc_id) FROM ("
        "  SELECT doc_id, (regexp_matches(body, 'EML_[a-z2-7]{16}', 'g'))[1] AS token"
        "  FROM documents WHERE kind = 'complaint') AS mentions "
        "GROUP BY token ORDER BY md5(token) LIMIT %s",
        (TOKEN_QUESTIONS,),
    ).fetchall()
    filters = {"audiences": [CASE_WORK], "kinds": ["complaint"], "dispute_id": None, "merchant_id": None}
    first = dict.fromkeys(KEYWORD_WAYS, 0)
    for token, doc_ids in tokens:
        for way in KEYWORD_WAYS:
            ranking = corpus.by_keyword(way, f"complaints that mention {token}", filters)
            first[way] += bool(ranking) and ranking[0].split("#")[0] in doc_ids
    return {way: round(count / len(tokens), 4) for way, count in first.items()}


def choose(report: dict) -> dict:
    """Apply the rule stated at the top of this file to the development results.

    このファイルの冒頭に書いた決まりを、開発用の結果に当てはめる。
    """

    def keyword_quality(way: str) -> tuple:
        """Step 1 of the rule for one keyword ranking.

        決まりの 1 を、キーワードの順位付け1つに当てはめる。
        """
        mean = sum(report[scope][f"keyword:{way}"]["mean_reciprocal_rank"] for scope in SCOPES) / len(SCOPES)
        return (round(mean, 4), way == IN_USE[0])

    keyword_way = max(KEYWORD_WAYS, key=keyword_quality)

    def merge_quality(way: str) -> tuple:
        """Step 2 of the rule for one way of merging.

        決まりの 2 を、合わせ方1つに当てはめる。
        """
        policies = report["among_policies"][f"{keyword_way}+{way}"]
        everything = report["among_everything"][f"{keyword_way}+{way}"]
        return (policies["top5"], policies["mean_reciprocal_rank"], everything["top5"], way == IN_USE[1])

    merge_way = max(MERGE_WAYS, key=merge_quality)
    plain = report["among_policies"][f"{keyword_way}+{merge_way}"]
    diverse = report["among_policies"][f"{keyword_way}+{merge_way}+mmr"]
    return {
        "keyword_ranking": keyword_way,
        "merging": merge_way,
        "diversity": diverse["top5"] > plain["top5"] and diverse["top3"] >= plain["top3"],
    }


def main() -> int:
    """Command-line entry point: compare on the development questions, choose, confirm on the held-out ones.

    コマンドラインの入口: 開発用の質問で比べ、選び、封をした質問で確かめる。
    """
    parser = argparse.ArgumentParser(description="Compare ways of searching and choose one by a fixed rule.")
    parser.add_argument("--questions", type=Path, default=Path("training/retrieval_questions.json"))
    parser.add_argument("--held-out", type=Path, default=Path("training/retrieval_questions_heldout.json"))
    parser.add_argument("--report-out", type=Path, default=Path("docs/evidence/retrieval-comparison.json"))
    parser.add_argument("--skip-held-out", action="store_true", help="compare and choose only")
    args = parser.parse_args()
    settings = get_settings()
    index, embedder = build(settings)
    combinations = [(keyword_way, merge_way) for keyword_way in KEYWORD_WAYS for merge_way in MERGE_WAYS]
    with psycopg.connect(app_conninfo(settings)) as connection:
        corpus = Corpus(connection, index, embedder)
        development = measure(corpus, json.loads(args.questions.read_text(encoding="utf-8")), combinations)
        chosen = choose(development)
        report = {
            "measure": "the right section of the right policy; top1/top3/top5 and mean reciprocal rank",
            "chunks": len(corpus.ids),
            "development": development,
            "tokens_found_first_by_keyword_ranking": token_questions(corpus),
            "in_use": {"keyword_ranking": IN_USE[0], "merging": IN_USE[1], "diversity": False},
            "chosen_by_the_rule": chosen,
            "held_out_looked_at": "twice: first the chosen and the in-use combination, then all of them",
        }
        if not args.skip_held_out:
            held_out_questions = json.loads(args.held_out.read_text(encoding="utf-8"))
            report["held_out"] = measure(corpus, held_out_questions, combinations)
            report["decision"] = (
                "The combination in use is kept. The combination the rule chose was not adopted; "
                "the reasons are at the top of training/retrieval_comparison.py and in ADR 0014."
            )
    args.report_out.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    for scope in SCOPES:
        print(f"\n{scope} (development): top1 / top3 / top5 / mean reciprocal rank of the right section")
        for way, found in sorted(development[scope].items()):
            print(f"  {way:36s} {found['top1']:.3f} {found['top3']:.3f} {found['top5']:.3f} "
                  f"{found['mean_reciprocal_rank']:.3f}")  # fmt: skip
    print("\ntokens found first:", report["tokens_found_first_by_keyword_ranking"])
    print("chosen by the rule:", chosen)
    for scope, ways in report.get("held_out", {}).items():
        print(f"\n{scope} (held out)")
        for way, found in sorted(ways.items()):
            print(f"  {way:36s} {found['top1']:.3f} {found['top3']:.3f} {found['top5']:.3f} "
                  f"{found['mean_reciprocal_rank']:.3f}")  # fmt: skip
    return 0


if __name__ == "__main__":
    sys.exit(main())
