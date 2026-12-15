"""Hybrid search: keyword search and vector search, merged by rank.

    question --> full-text search in PostgreSQL --> ranking 1 --+
             \\                                                  +--> merged by rank --> hits
              --> embedding --> nearest vectors in Qdrant --> ranking 2 --+

The two searches fail in different ways. Keyword search finds exact words (an ID, "CVV", a
token) and misses a question that is worded differently from the text. Vector search finds
passages that mean the same in other words and is weak on IDs. Their scores are on different
scales, so they are merged by position only (reciprocal rank fusion): a chunk gets
1 / (60 + position) from each ranking it appears in, and the sums are sorted. When the
question holds an exact reference (a token, an ID), the keyword hits come first.

If the vector side fails (Qdrant stopped, the model missing), the answer comes from keyword
search alone and is marked as degraded. A search never fails because of the vector side.

Every search names the audiences it may see. The filter is applied inside both searches, so a
chunk outside the audience cannot enter the merged list.

The question itself is never written to a log: an analyst may have typed a value into it.

ハイブリッド検索: キーワード検索とベクトル検索を、順位で合わせる。

2つの検索は、失敗の仕方が違う。キーワード検索は、同じ語（ID、"CVV"、トークン）を見つけるが、
文書と違う言い回しの質問を取りこぼす。ベクトル検索は、別の言葉で同じ意味の箇所を見つけるが、ID には弱い。
点数の物差しが違うので、順位だけで合わせる（reciprocal rank fusion）: チャンクは、出てきた順位表ごとに
1 / (60 + 順位) をもらい、その合計で並べる。質問に正確な参照（トークン、ID）が入っているときは、
キーワードでの結果を先に並べる。

ベクトルの側が失敗したら（Qdrant が止まっている、モデルがない）、キーワード検索だけで答え、
「劣化モード」と印を付ける。ベクトルの側のせいで、検索そのものが失敗することはない。

検索は、見てよい範囲を必ず指定する。絞り込みは両方の検索の中でかけるので、範囲の外のチャンクが、
合わせた一覧に入ることはない。

質問そのものは、ログに書かない: アナリストが、値を打ち込んでいるかもしれない。
"""

import logging
import re
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date

import psycopg
from psycopg.rows import dict_row

from riskcopilot.retrieval.chunking import STAFF
from riskcopilot.retrieval.embedding import Embedder
from riskcopilot.retrieval.vectors import VectorIndex

logger = logging.getLogger(__name__)

# The constant of reciprocal rank fusion. 60 is the value of the paper that introduced it.
# reciprocal rank fusion の定数。60 は、この方法を提案した論文の値。
RRF_K = 60
# How many chunks each search contributes before the rankings are merged.
# 順位を合わせる前に、それぞれの検索から取るチャンクの数。
CANDIDATES = 30

# An exact reference in a question: a token, or an ID such as CB-77812, M-20431, POL-007.
# 質問の中の正確な参照: トークンか、CB-77812、M-20431、POL-007 のような ID。
_REFERENCE = re.compile(r"\b(?:[A-Z]{2,3}_[a-z2-7]{16}|[A-Z]{1,5}-\d{3,})\b")

HYBRID = "hybrid"
KEYWORD_ONLY = "keyword_only"

# How much a word counts by where it stands: in the text, (unused), in the section heading, in the title.
# PostgreSQL's default makes a title word count ten times a text word; then a common word in a title
# beats the one rare word in a text that the question is about.
# 語がどこにあるかで、どれだけ数えるか: 本文、（未使用）、節の見出し、題名。
# PostgreSQL の既定では、題名の語が本文の語の 10 倍に数えられる。それだと、題名のありふれた語が、
# 質問の要である「本文の珍しい1語」に勝ってしまう。
FIELD_WEIGHTS = [0.4, 0.4, 0.7, 1.0]

# Keyword ranking. PostgreSQL's own ranking counts how often a word occurs and where, and treats
# every word of the question alike. Here each word is also weighted by how rare it is among all
# chunks (inverse document frequency, as in BM25): "CVV" says more about what is asked than "card".
#   terms     the words of the question, stemmed, without common words ("the", "is")
#   weighted  each word with its weight: the fewer chunks hold it, the higher
#   result    the chunks that hold any of the words, by the sum of weight x PostgreSQL's rank;
#             chunks that hold an exact reference of the question (a token, an ID) come before all others
# キーワードでの順位付け。PostgreSQL の順位付けは、語が何回・どこに出てくるかを数え、質問の語をどれも
# 同じ重さで扱う。ここでは、語ごとに「全チャンクの中でどれだけ珍しいか」の重みも掛ける（BM25 と同じ
# 考え方の inverse document frequency）: "CVV" は "card" より、何を尋ねているかをよく表す。
#   terms     質問の語。語幹にそろえ、ありふれた語（"the"、"is"）を除いたもの
#   weighted  語ごとの重み: その語を持つチャンクが少ないほど、重い
#   result    どれかの語を持つチャンクを、「重み × PostgreSQL の順位」の合計で並べたもの。
#             質問の中の正確な参照（トークン、ID）を持つチャンクは、ほかのすべてより先に並べる
_KEYWORD_SQL = """
WITH terms AS (
    SELECT plainto_tsquery('simple', lexeme) AS term
    FROM unnest(tsvector_to_array(to_tsvector('english', %(question)s))) AS lexeme
), weighted AS (
    SELECT term, ln(1 + ((SELECT count(*) FROM chunks) - held + 0.5) / (held + 0.5)) AS weight
    FROM terms, LATERAL (SELECT count(*) AS held FROM chunks WHERE search @@ term) AS frequency
    WHERE numnode(term) > 0
)
SELECT chunk_id
FROM chunks JOIN weighted ON search @@ term
WHERE audience = ANY(%(audiences)s)
  AND (%(kinds)s::text[] IS NULL OR kind = ANY(%(kinds)s))
  AND (%(dispute_id)s::text IS NULL OR dispute_id = %(dispute_id)s)
  AND (%(merchant_id)s::text IS NULL OR merchant_id = %(merchant_id)s)
  AND (%(reason_code)s::text IS NULL OR reason_code = %(reason_code)s)
  AND (%(payment_method)s::text IS NULL OR payment_method = %(payment_method)s)
  AND (%(date_from)s::date IS NULL OR document_date >= %(date_from)s)
  AND (%(date_to)s::date IS NULL OR document_date <= %(date_to)s)
GROUP BY chunk_id
ORDER BY (
    SELECT bool_or(search @@ plainto_tsquery('english', reference))
    FROM unnest(%(references)s::text[]) AS reference
) DESC NULLS LAST, sum(weight * ts_rank(%(field_weights)s::float4[], search, term, 1)) DESC, chunk_id
LIMIT %(limit)s
"""


# Everything a search can be narrowed by. A caller names the ones it uses; the others do not narrow.
# 検索を絞り込めるもののすべて。呼ぶ側は、使うものだけを指定する。指定しないものは、絞り込まない。
FILTERS = ("kinds", "dispute_id", "merchant_id", "reason_code", "payment_method", "date_from", "date_to")


@dataclass(frozen=True)
class Hit:
    """One search result: a chunk, and where each search ranked it (None: that search did not find it).

    検索結果1件: チャンクと、それぞれの検索での順位（None は、その検索では見つからなかった）。
    """

    chunk_id: str
    doc_id: str
    kind: str
    title: str
    section: str
    text: str
    score: float
    keyword_rank: int | None
    vector_rank: int | None


@dataclass(frozen=True)
class SearchResult:
    """The hits of one search, and how they were found.

    `mode` is "hybrid" or "keyword_only". `degraded` is True when the vector side was wanted and
    could not be used; `note` then says so in words that can be shown to the person asking.

    1回の検索の結果と、それをどう見つけたか。

    `mode` は "hybrid" か "keyword_only"。`degraded` は、ベクトルの側を使いたかったのに使えなかった
    ときに True。そのとき `note` には、尋ねた人にそのまま見せられる説明が入る。
    """

    hits: list[Hit]
    mode: str
    degraded: bool = False
    note: str = ""


def fuse(rankings: Sequence[Sequence[str]], limit: int, k: int = RRF_K) -> list[tuple[str, float]]:
    """Merge rankings by position (reciprocal rank fusion). Out: (ID, score), best first.

    Example: fuse([["a", "b"], ["b", "c"]], limit=3) -> b first (it is in both), then a, then c.
    Ties are broken by ID, so the same input always gives the same order.

    順位表を、順位だけで合わせる（reciprocal rank fusion）。出力:（ID、点数）を、良い順に。

    例: fuse([["a", "b"], ["b", "c"]], limit=3) → b が先頭（両方にある）、次に a、次に c。
    同点は ID の順で決めるので、同じ入力からは、いつも同じ並びになる。
    """
    scores: dict[str, float] = {}
    for ranking in rankings:
        for position, item in enumerate(ranking, start=1):
            scores[item] = scores.get(item, 0.0) + 1.0 / (k + position)
    return sorted(scores.items(), key=lambda pair: (-pair[1], pair[0]))[:limit]


def merge(
    question: str, by_keyword: Sequence[str], by_vector: Sequence[str] | None, limit: int
) -> list[tuple[str, float]]:
    """Merge the keyword ranking and the vector ranking of one question the way search does it.

    Normally the two are fused by position. When the question holds an exact reference (a token
    such as "EML_qgxcfr3mud4i3mgx", or an ID such as "CB-77812"), the person is looking for that
    very thing, and only keyword search can find it: the keyword hits then come first, in their
    order, and vector hits fill the places that are left.
    `by_vector` is None when the vector side is unavailable.

    1つの質問の、キーワードでの順位表とベクトルでの順位表を、検索と同じやり方で合わせる。

    ふつうは、2つを順位で合わせる。質問に正確な参照（"EML_qgxcfr3mud4i3mgx" のようなトークンや、
    "CB-77812" のような ID）が入っているときは、尋ねた人は「まさにそれ」を探していて、それを見つけられるのは
    キーワード検索だけ: キーワードでの結果を、その順のまま先に並べ、残りの場所をベクトルでの結果で埋める。
    ベクトルの側が使えないとき、`by_vector` は None。
    """
    if by_vector is None:
        return fuse([by_keyword], limit)
    if not _REFERENCE.search(question):
        return fuse([by_keyword, by_vector], limit)
    ordered = [*by_keyword, *(chunk_id for chunk_id in by_vector if chunk_id not in set(by_keyword))]
    return [
        (chunk_id, 1.0 / (RRF_K + position)) for position, chunk_id in enumerate(ordered[:limit], start=1)
    ]


def keyword_search(connection: psycopg.Connection, question: str, filters: dict, limit: int) -> list[str]:
    """The IDs of the chunks that share words with the question, best first (PostgreSQL full-text).

    A chunk matches when it holds any word of the question. One that holds more of them, rarer
    ones, more often and in its title, ranks higher. Common words ("the", "is") are ignored.
    Chunks that hold an exact reference of the question (a token, an ID) come before all others.

    質問と同じ語を持つチャンクの ID を、良い順に返す（PostgreSQL の全文検索）。

    質問の語のどれかを持つチャンクが当たる。より多くの語を、より珍しい語を、より多く、題名に持つものが
    上になる。ありふれた語（"the"、"is"）は無視する。
    質問の中の正確な参照（トークン、ID）を持つチャンクは、ほかのすべてより先に並ぶ。
    """
    parameters = (
        dict.fromkeys(FILTERS)
        | filters
        | {
            "question": question,
            "limit": limit,
            "field_weights": FIELD_WEIGHTS,
            "references": _REFERENCE.findall(question),
        }
    )
    return [row[0] for row in connection.execute(_KEYWORD_SQL, parameters)]


class Retriever:
    """Search over the indexed chunks. Built once, used for every search.

    Without an index or an embedder it works in keyword-only mode and says so.

    索引したチャンクの検索。一度作って、すべての検索で使う。

    索引か embedding の部品がなければ、キーワードだけのモードで動き、そのことを明示する。
    """

    def __init__(self, index: VectorIndex | None, embedder: Embedder | None) -> None:
        """Remember the vector index and the embedder (either may be None).

        ベクトルの索引と、embedding の部品を覚える（どちらも None でよい）。
        """
        self.index = index
        self.embedder = embedder

    def search(
        self,
        connection: psycopg.Connection,
        question: str,
        *,
        audiences: Sequence[str] = (STAFF,),
        kinds: Sequence[str] | None = None,
        dispute_id: str | None = None,
        merchant_id: str | None = None,
        reason_code: str | None = None,
        payment_method: str | None = None,
        date_from: date | None = None,
        date_to: date | None = None,
        limit: int = 5,
    ) -> SearchResult:
        """Find the chunks that best answer a question.

        In: a connection, the question, the audiences the asker may see (default: what every
        member of staff may see), and optional filters: the kinds of document, a dispute, a
        merchant, a reason code, a payment method, and the first and last day a document was
        received. Both the full-text side and the vector side are filtered, by the same values;
        a filter by a field leaves out what does not have that field (a policy has no reason
        code). Out: up to `limit` hits, best first, with the mode they were found in.
        Example: search(conn, "may we keep the CVV?") -> first hit "policy:POL-007#2".

        質問にいちばんよく答えるチャンクを見つける。

        入力: 接続、質問、尋ねた人が見てよい範囲（既定は、社員全員が見てよいもの）、任意の絞り込み:
        文書の種類、dispute、加盟店、reason code、支払い方法、文書を受け取った日の最初と最後。
        全文の側とベクトルの側の両方を、同じ値で絞り込む。ある項目で絞り込むと、その項目を持たない
        ものは外れる（ポリシーには reason code がない）。
        出力: 最大 `limit` 件を良い順に。どのモードで見つけたかも付く。
        """
        filters = {
            "audiences": list(audiences),
            "kinds": list(kinds) if kinds else None,
            "dispute_id": dispute_id,
            "merchant_id": merchant_id,
            "reason_code": reason_code,
            "payment_method": payment_method,
            "date_from": date_from,
            "date_to": date_to,
        }
        by_keyword = keyword_search(connection, question, filters, CANDIDATES)
        by_vector, note = self._vector_search(question, filters)
        fused = merge(question, by_keyword, by_vector, limit)
        with connection.cursor(row_factory=dict_row) as cursor:
            rows = cursor.execute(
                "SELECT chunk_id, doc_id, kind, title, section, text FROM chunks "
                "WHERE chunk_id = ANY(%s) AND audience = ANY(%s)",
                ([chunk_id for chunk_id, _ in fused], list(audiences)),
            ).fetchall()
        found = {row["chunk_id"]: row for row in rows}
        hits = [
            Hit(
                **found[chunk_id],
                score=round(score, 6),
                keyword_rank=by_keyword.index(chunk_id) + 1 if chunk_id in by_keyword else None,
                vector_rank=by_vector.index(chunk_id) + 1 if by_vector and chunk_id in by_vector else None,
            )
            for chunk_id, score in fused
            if chunk_id in found
        ]
        if by_vector is None:
            return SearchResult(hits, KEYWORD_ONLY, degraded=True, note=note)
        return SearchResult(hits, HYBRID)

    def _vector_search(self, question: str, filters: dict) -> tuple[list[str] | None, str]:
        """The vector ranking, or None with the reason when the vector side cannot be used.

        ベクトルでの順位表。ベクトルの側が使えないときは、None と、その理由。
        """
        if self.index is None or self.embedder is None:
            return None, "Semantic search is not configured; results come from keyword search only."
        try:
            vector = self.embedder.embed([question])[0]
            return self.index.search(vector, **filters, limit=CANDIDATES), ""
        except Exception as error:
            # Whatever went wrong on the vector side, search goes on without it.
            # ベクトルの側で何が起きても、検索はそれ抜きで続ける。
            logger.warning("vector search unavailable (%s); using keyword search only", type(error).__name__)
            return (
                None,
                "Semantic search is unavailable; results come from keyword search only (degraded mode).",
            )
