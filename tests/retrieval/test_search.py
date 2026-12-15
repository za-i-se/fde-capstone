"""Indexing and hybrid search on the small dataset: a real PostgreSQL, an in-memory vector index.

小さいデータセットでの、索引づくりとハイブリッド検索のテスト: 本物の PostgreSQL と、メモリ上のベクトルの索引。
"""

import json
import logging
import uuid

import pytest
from qdrant_client import QdrantClient

from riskcopilot.protection.text import CARD_NUMBER, is_luhn_valid, remaining_shapes
from riskcopilot.retrieval.chunking import CASE_WORK, RESTRICTED, STAFF, Chunk, for_embedding
from riskcopilot.retrieval.indexer import looks_clean, status, sync_chunks, sync_vectors
from riskcopilot.retrieval.search import HYBRID, KEYWORD_ONLY, Retriever, fuse, keyword_search, merge
from riskcopilot.retrieval.vectors import VectorIndex, connect, point_id

CVV_QUESTION = "may we store the card verification value"
EVERYONE = (STAFF, CASE_WORK)
NO_FILTER = {"audiences": list(EVERYONE), "kinds": None, "dispute_id": None, "merchant_id": None}


def chunk(chunk_id="policy:POL-900#0", text="Refunds need an approver.", audience=STAFF, kind="policy"):
    """A chunk for a test. / テスト用のチャンク。"""
    doc_id = chunk_id.split("#")[0]
    return Chunk(
        chunk_id, doc_id, int(chunk_id.split("#")[1]), kind, "Test", "", text, None, None, None, audience
    )


# --- merging two rankings / 2つの順位表を合わせる ---


def test_fuse_puts_what_both_searches_found_first():
    """A chunk found by both searches beats one that a single search ranked first.

    両方の検索が見つけたチャンクは、片方だけが1位にしたチャンクより上になる。
    """
    merged = fuse([["a", "b", "c"], ["b", "d"]], limit=4)

    assert [item for item, _ in merged] == ["b", "a", "d", "c"]
    assert merged[0][1] == pytest.approx(1 / 62 + 1 / 61)


def test_fuse_is_stable_and_respects_the_limit():
    """Equal scores are ordered by ID, and no more than `limit` items come back.

    同点は ID の順になる。`limit` 件より多くは返らない。
    """
    merged = fuse([["b"], ["a"]], limit=5)

    assert [item for item, _ in merged] == ["a", "b"]
    assert len(fuse([["a", "b", "c"]], limit=2)) == 2
    assert fuse([[], []], limit=3) == []


# --- the two indexes / 2つの索引 ---


def test_every_readable_document_is_chunked_by_the_application_role(indexed):
    """All documents with text have chunks; policies are cut into sections; nothing was refused.

    文章のある文書は、すべてチャンクになっている。ポリシーは節に切られている。断られたものはない。
    """
    with_text, chunked = indexed.app.execute(
        "SELECT (SELECT count(*) FROM documents WHERE extraction <> 'unreadable' AND body <> ''), "
        "(SELECT count(DISTINCT doc_id) FROM chunks)"
    ).fetchone()
    policies, sections = indexed.app.execute(
        "SELECT count(DISTINCT doc_id), count(*) FROM chunks WHERE kind = 'policy'"
    ).fetchone()

    assert chunked == with_text > 0
    assert policies == 20
    assert sections > 100
    assert indexed.chunk_counts["refused"] == 0
    assert indexed.chunk_counts["added"] == indexed.vector_counts["written"]


def test_indexing_again_changes_nothing(indexed):
    """A second run finds every chunk and every vector in place and writes none.

    もう一度動かすと、すべてのチャンクとベクトルがそのままあり、何も書かない。
    """
    chunks = sync_chunks(indexed.app)
    vectors = sync_vectors(indexed.app, indexed.index, indexed.embedder)
    indexed.app.rollback()

    assert (chunks["added"], chunks["changed"], chunks["removed"]) == (0, 0, 0)
    assert chunks["unchanged"] == indexed.chunk_counts["added"]
    assert (vectors["written"], vectors["removed"]) == (0, 0)
    assert status(indexed.app, indexed.index)["in_sync"]


def test_changed_and_deleted_documents_are_followed(indexed):
    """An edited document is indexed again, and a deleted one disappears from both indexes.

    書き換えた文書は索引し直され、消した文書は両方の索引から消える。
    """
    owner = indexed.owner
    edited, deleted = [
        row[0]
        for row in owner.execute(
            "SELECT doc_id FROM documents WHERE kind = 'complaint' AND length(body) < 900 "
            "ORDER BY doc_id LIMIT 2"
        )
    ]
    owner.execute(
        "UPDATE documents SET body = 'The refund never reached my account.' WHERE doc_id = %s", (edited,)
    )
    owner.execute("DELETE FROM documents WHERE doc_id = %s", (deleted,))

    chunks = sync_chunks(owner)
    vectors = sync_vectors(owner, indexed.index, indexed.embedder)
    in_index = set(indexed.index.stored())
    owner.rollback()
    repaired = sync_vectors(indexed.app, indexed.index, indexed.embedder)

    assert chunks["changed"] == 1
    assert (vectors["written"], vectors["removed"]) == (1, 1)
    assert f"{deleted}#0" not in in_index
    assert (repaired["written"], repaired["removed"]) == (2, 0)
    assert status(indexed.app, indexed.index)["in_sync"]


def test_chunk_with_a_shape_of_sensitive_data_is_refused_and_recorded(indexed):
    """If protection ever missed a value, the last check keeps the chunk out and writes a security event.

    もし保護が値を取りこぼしていたら、最後の検査がそのチャンクを索引に入れず、セキュリティイベントを残す。
    """
    owner = indexed.owner
    owner.execute(
        "INSERT INTO documents (doc_id, kind, source_id, format, body) VALUES "
        "('complaint:CMP-LEAK', 'complaint', 'CMP-LEAK', 'text', "
        "'Please refund me. My card is 4111 1111 1111 1111 and my mail is someone@mail.example.')"
    )

    counts = sync_chunks(owner)
    stored = owner.execute("SELECT count(*) FROM chunks WHERE doc_id = 'complaint:CMP-LEAK'").fetchone()[0]
    events = owner.execute(
        "SELECT kind, record_ref, detail FROM security_events WHERE source = 'retrieval_index'"
    ).fetchall()
    owner.rollback()

    assert counts["refused"] == 1
    assert stored == 0
    assert [(kind, ref) for kind, ref, _ in events] == [("leakage_blocked", "complaint:CMP-LEAK#0")]
    assert "4111" not in events[0][2]


def test_last_check_ignores_what_protection_itself_leaves_behind():
    """Tokens, removal markers and blanked-out marks pass; a clear phone number or card number does not.

    トークン、取り除いた印、伏せ字は通す。平文の電話番号やカード番号は通さない。
    """
    protected = (
        "Name : NAM_cgsoffsq6iz3wimb\nPassword [SECRET:password removed], CVV [CVV removed], XXXX XXXX"
    )

    assert looks_clean(chunk(text=protected))
    assert remaining_shapes(protected) == []
    assert not looks_clean(chunk(text="Call me on +91 98765 43210"))
    assert remaining_shapes("card 4111 1111 1111 1111 or v@mail.example") == ["pan", "email"]


def test_vector_index_holds_ids_and_filter_fields_and_no_text(indexed):
    """A point's payload is exactly its ID, its filter fields, a fingerprint and the model name.

    点に付いている情報は、ID、絞り込みの項目、指紋、モデルの名前だけ。
    """
    payloads = list(indexed.index.payloads())

    assert len(payloads) == indexed.chunk_counts["added"]
    assert {key for payload in payloads for key in payload} == {
        "chunk_id", "doc_id", "kind", "audience", "dispute_id", "merchant_id", "reason_code",
        "payment_method", "document_day", "content_hash", "model",
    }  # fmt: skip


def test_nothing_that_is_indexed_holds_a_planted_value_or_a_card_number(indexed, out):
    """Leak test for the vector store and the search index (sink 2).

    The chunk texts, the texts given to the embedding model and every payload in the vector index
    are searched for all planted values and for anything shaped like a valid card number.

    ベクトルストアと検索の索引の漏えいテスト（出口2）。

    チャンクの文章、embedding のモデルに渡す文章、ベクトルの索引のすべての付属の情報から、仕込んだ値すべてと、
    有効なカード番号の形をしたものを探す。
    """
    canaries = [canary["value"] for canary in json.loads((out / "canaries.json").read_text())]
    rows = indexed.app.execute("SELECT chunk_id, title, section, text FROM chunks").fetchall()
    stored = "\n".join(f"{chunk_id}\n{title}\n{section}\n{text}" for chunk_id, title, section, text in rows)
    embedded = "\n".join(for_embedding(title, section, text) for _, title, section, text in rows)
    points, _ = indexed.index.client.scroll("chunks", limit=100_000, with_payload=True, with_vectors=False)
    payloads = json.dumps([[str(point.id), point.payload] for point in points])
    everything = "\n".join([stored, embedded, payloads])
    card_numbers = [
        match.group() for match in CARD_NUMBER.finditer(everything) if is_luhn_valid(match.group())
    ]

    assert len(canaries) > 50
    assert len(rows) == len(points) > 100
    assert [value for value in canaries if value in everything] == []
    assert card_numbers == []
    assert not any(remaining_shapes(text) for _, _, _, text in rows)


def test_vectors_of_another_model_are_written_again(word_embedder):
    """Vectors of two models cannot be compared, so a model change makes every point out of date.

    2つのモデルのベクトルは比べられない。モデルを替えたら、すべての点が「古い」扱いになる。
    """
    client = QdrantClient(":memory:")
    first = VectorIndex(client, "chunks", "model-one", word_embedder.size)
    first.ensure()
    first.upsert([chunk()], word_embedder.embed(["Refunds need an approver."]))
    second = VectorIndex(client, "chunks", "model-two", word_embedder.size)

    assert list(first.stored()) == ["policy:POL-900#0"]
    assert second.stored() == {}


# --- searching / 検索 ---


def test_keyword_search_finds_the_section_that_uses_the_words(indexed):
    """A question about the card verification value leads to that section of the card data policy.

    カードの確認コード（CVV）についての質問は、カードデータのポリシーの、その節に行き着く。
    """
    found = keyword_search(indexed.app, CVV_QUESTION, NO_FILTER | {"kinds": ["policy"]}, 5)

    assert found[0].startswith("policy:POL-007#")
    assert keyword_search(indexed.app, "the of and", NO_FILTER, 5) == []


def test_hybrid_search_reports_where_each_search_ranked_a_hit(indexed):
    """A hybrid result names its mode, and every hit says how keyword and vector search ranked it.

    ハイブリッドの結果は、モードを名乗る。どの結果も、キーワード検索とベクトル検索での順位を持つ。
    """
    result = Retriever(indexed.index, indexed.embedder).search(indexed.app, CVV_QUESTION, kinds=["policy"])

    assert result.mode == HYBRID
    assert not result.degraded
    assert result.hits[0].doc_id == "policy:POL-007"
    assert result.hits[0].section == "Card verification values"
    assert result.hits[0].keyword_rank == 1
    assert all(hit.keyword_rank or hit.vector_rank for hit in result.hits)
    assert [hit.score for hit in result.hits] == sorted((hit.score for hit in result.hits), reverse=True)
    assert 0 < len(result.hits) <= 5


def test_search_shows_only_what_every_member_of_staff_may_see_unless_told_otherwise(indexed):
    """Without a stated audience a search returns policies only; complaints need the case-work audience.

    見てよい範囲を指定しない検索は、ポリシーだけを返す。苦情を見るには、「ケースの担当」の指定が要る。
    """
    retriever = Retriever(indexed.index, indexed.embedder)
    question = "I did not authorise this payment and want my money back"

    default = retriever.search(indexed.app, question, limit=10)
    wider = retriever.search(indexed.app, question, audiences=EVERYONE, limit=10)

    assert {hit.kind for hit in default.hits} == {"policy"}
    assert "complaint" in {hit.kind for hit in wider.hits}


def test_restricted_chunk_is_never_returned_to_an_audience_that_may_not_see_it(indexed):
    """A restricted note stays out of keyword search, vector search and the merged list alike.

    制限つきのメモは、キーワード検索にも、ベクトル検索にも、合わせた一覧にも出てこない。
    """
    owner = indexed.owner
    doc_id = owner.execute("SELECT doc_id FROM documents WHERE kind = 'policy' LIMIT 1").fetchone()[0]
    note = Chunk(
        f"{doc_id}#900", doc_id, 900, "policy", "Investigation note", "", "zebra crossing informant payout",
        None, None, None, RESTRICTED,
    )  # fmt: skip
    owner.execute(
        "INSERT INTO chunks (chunk_id, doc_id, position, kind, title, text, audience, content_hash) "
        "VALUES (%s, %s, 900, 'policy', %s, %s, %s, %s)",
        (note.chunk_id, doc_id, note.title, note.text, note.audience, note.content_hash),
    )
    indexed.index.upsert([note], indexed.embedder.embed([note.text]))
    retriever = Retriever(indexed.index, indexed.embedder)
    question = "zebra crossing informant payout"

    for_staff = retriever.search(owner, question, audiences=EVERYONE, limit=10)
    by_vector = indexed.index.search(indexed.embedder.embed([question])[0], audiences=EVERYONE, limit=30)
    by_keyword = keyword_search(owner, question, NO_FILTER, 30)
    for_investigators = retriever.search(owner, question, audiences=(*EVERYONE, RESTRICTED), limit=10)
    owner.rollback()
    indexed.index.delete([note.chunk_id])

    assert note.chunk_id not in [hit.chunk_id for hit in for_staff.hits]
    assert note.chunk_id not in by_vector
    assert note.chunk_id not in by_keyword
    assert for_investigators.hits[0].chunk_id == note.chunk_id


def test_search_inside_a_dispute_returns_only_that_dispute(indexed):
    """With a dispute filter, every hit is a document of that dispute.

    異議で絞り込むと、どの結果も、その異議の文書になる。
    """
    result = Retriever(indexed.index, indexed.embedder).search(
        indexed.app, "proof that the order was delivered", audiences=EVERYONE, dispute_id="CB-77812"
    )
    belongs = dict(indexed.app.execute("SELECT doc_id, dispute_id FROM documents WHERE kind = 'evidence'"))

    assert result.hits
    assert {belongs[hit.doc_id] for hit in result.hits} == {"CB-77812"}
    assert result.hits[0].title == "delivery proof"


# --- when the vector side is down / ベクトルの側が落ちているとき ---


def test_search_falls_back_to_keyword_search_when_the_vector_database_is_down(indexed, caplog):
    """With nothing listening at the address, search still answers, marks the result, and logs no question.

    そのアドレスで何も待ち受けていなくても、検索は答え、結果に印を付ける。質問は、ログに書かない。
    """
    down = VectorIndex(connect("http://127.0.0.1:9"), "chunks", indexed.embedder.name, indexed.embedder.size)

    with caplog.at_level(logging.WARNING):
        result = Retriever(down, indexed.embedder).search(indexed.app, CVV_QUESTION, kinds=["policy"])

    assert result.mode == KEYWORD_ONLY
    assert result.degraded
    assert "degraded mode" in result.note
    assert result.hits[0].doc_id == "policy:POL-007"
    assert all(hit.vector_rank is None for hit in result.hits)
    assert "vector search unavailable" in caplog.text
    assert "verification" not in caplog.text


def test_search_without_a_vector_index_says_so(indexed):
    """A retriever that was given no index or embedder works by keywords and explains why.

    索引も embedding の部品も渡されていない検索は、キーワードで動き、その理由を説明する。
    """
    result = Retriever(None, None).search(indexed.app, CVV_QUESTION)

    assert result.mode == KEYWORD_ONLY
    assert result.degraded
    assert "not configured" in result.note
    assert result.hits


def test_vector_index_is_rebuilt_after_it_was_lost(indexed):
    """After an outage that lost the index: search degrades, re-indexing restores everything, search recovers.

    索引が失われた障害のあと: 検索は劣化モードになり、索引の作り直しですべてが戻り、検索も元に戻る。
    """
    retriever = Retriever(indexed.index, indexed.embedder)
    total = indexed.chunk_counts["added"]
    indexed.index.drop()

    during = retriever.search(indexed.app, CVV_QUESTION, kinds=["policy"])
    before_repair = status(indexed.app, indexed.index)
    repair = sync_vectors(indexed.app, indexed.index, indexed.embedder)
    after = retriever.search(indexed.app, CVV_QUESTION, kinds=["policy"])

    assert during.degraded
    assert during.hits[0].doc_id == "policy:POL-007"
    assert (before_repair["vector_index"], before_repair["missing_or_out_of_date"]) == (0, total)
    assert not before_repair["in_sync"]
    assert repair == {"written": total, "relabelled": 0, "unchanged": 0, "removed": 0}
    assert status(indexed.app, indexed.index)["in_sync"]
    assert after.mode == HYBRID


def test_repair_writes_only_what_is_missing(indexed):
    """After a partial loss, re-indexing embeds the missing chunks and leaves the rest alone.

    一部だけ失われたあとの作り直しは、足りないチャンクだけをベクトルにし、残りには触らない。
    """
    lost = sorted(indexed.index.stored())[:7]
    indexed.index.delete(lost)

    repair = sync_vectors(indexed.app, indexed.index, indexed.embedder)

    assert (repair["written"], repair["removed"]) == (7, 0)
    assert repair["unchanged"] == indexed.chunk_counts["added"] - 7
    assert status(indexed.app, indexed.index)["in_sync"]


def test_status_reports_an_unreachable_vector_database(indexed):
    """The status command does not fail when the vector database is down; it says so.

    ベクトル DB が落ちていても、状態の確認は失敗せず、そのことを伝える。
    """
    down = VectorIndex(connect("http://127.0.0.1:9"), "chunks", indexed.embedder.name, indexed.embedder.size)

    report = status(indexed.app, down)

    assert report["vector_index"] == "unavailable"
    assert report["chunks"] == indexed.chunk_counts["added"]


def test_ids_and_fingerprints_never_look_like_a_card_number():
    """Point IDs and fingerprints hold no run of 13 or more digits, so a scan for card numbers stays quiet.

    点の ID にも指紋にも、13 桁以上の数字の並びが入らない。カード番号を探す走査に、何も引っかからない。
    """
    ids = [point_id(f"complaint:CMP-{number}#0") for number in range(3000)]
    fingerprints = [chunk(text=f"text {number}").content_hash for number in range(3000)]

    assert len(set(ids)) == 3000
    assert point_id("policy:POL-007#2") == point_id("policy:POL-007#2")
    assert not any(CARD_NUMBER.search(value) for value in [*ids, *fingerprints])
    assert all(len(value) == 64 and value.isalpha() for value in fingerprints)


# --- the real embedding model and a real Qdrant server / 本物の embedding のモデルと、本物の Qdrant ---


@pytest.fixture(scope="module")
def real(indexed, qdrant_url, real_embedder):
    """The small dataset indexed on the real Qdrant server with the real model, in a throwaway collection.

    小さいデータセットを、本物の Qdrant のサーバーに、本物のモデルで索引したもの。コレクションは使い捨て。
    """
    index = VectorIndex(
        connect(qdrant_url), f"chunks_test_{uuid.uuid4().hex[:12]}", real_embedder.name, real_embedder.size
    )
    try:
        written = sync_vectors(indexed.app, index, real_embedder)
        yield index, real_embedder, written
    finally:
        index.drop()


def test_real_model_gives_unit_vectors_that_follow_meaning(real_embedder):
    """384 numbers of length 1 per text, and a paraphrase is closer than an unrelated sentence.

    文章1つにつき、長さ 1 の 384 個の数。言い換えは、関係のない文より近い。
    """
    stored, paraphrase, unrelated = real_embedder.embed(
        [
            "The card verification value is never stored after authorisation.",
            "Are we allowed to keep the three-digit security code of a card?",
            "The weekly report shows the win rate by merchant.",
        ]
    )

    def closeness(a, b):
        """How alike two unit vectors are (1 = same direction).

        2つの単位ベクトルの近さ（1 なら同じ向き）。
        """
        return sum(x * y for x, y in zip(a, b, strict=True))

    assert len(stored) == real_embedder.size == 384
    assert closeness(stored, stored) == pytest.approx(1.0, abs=1e-3)
    assert closeness(stored, paraphrase) > closeness(stored, unrelated) + 0.1


def test_hybrid_search_on_the_real_services_answers_a_question_in_other_words(indexed, real):
    """A question that shares almost no word with the policy still finds it, through the vector side.

    ポリシーとほとんど同じ語を持たない質問でも、ベクトルの側を通じて、そのポリシーが見つかる。
    """
    index, embedder, written = real
    question = "Are we allowed to keep the three-digit security code of a card?"

    result = Retriever(index, embedder).search(indexed.app, question, kinds=["policy"])
    by_vector = index.search(embedder.embed([question])[0], audiences=[STAFF], kinds=["policy"], limit=3)

    assert written["written"] == indexed.chunk_counts["added"]
    assert result.mode == HYBRID
    assert by_vector[0].startswith("policy:POL-007#")
    assert "policy:POL-007" in [hit.doc_id for hit in result.hits[:3]]
    assert result.hits[0].vector_rank is not None


def test_real_vector_database_holds_no_text_and_no_planted_value(real, out):
    """Leak test on the real server: every point's ID and payload is searched for planted values and cards.

    本物のサーバーでの漏えいテスト: すべての点の ID と付属の情報から、仕込んだ値とカード番号を探す。
    """
    index, _, written = real
    canaries = [canary["value"] for canary in json.loads((out / "canaries.json").read_text())]
    points, offset = [], None
    while True:
        page, offset = index.client.scroll(
            index.collection, limit=500, offset=offset, with_payload=True, with_vectors=False
        )
        points += page
        if offset is None:
            break
    dump = json.dumps([[str(point.id), point.payload] for point in points])

    assert len(points) == written["written"] > 100
    assert {key for point in points for key in point.payload} == {
        "chunk_id", "doc_id", "kind", "audience", "dispute_id", "merchant_id", "reason_code",
        "payment_method", "document_day", "content_hash", "model",
    }  # fmt: skip
    assert [value for value in canaries if value in dump] == []
    assert [m.group() for m in CARD_NUMBER.finditer(dump) if is_luhn_valid(m.group())] == []


def test_search_on_the_real_services_survives_losing_the_vector_database(indexed, real):
    """Pointed at an address where nothing listens, the same search still answers from keywords.

    何も待ち受けていないアドレスに向けても、同じ検索が、キーワードから答える。
    """
    _, embedder, _ = real
    down = VectorIndex(connect("http://127.0.0.1:9"), "chunks", embedder.name, embedder.size)

    result = Retriever(down, embedder).search(indexed.app, CVV_QUESTION, kinds=["policy"])

    assert result.degraded
    assert result.hits[0].doc_id == "policy:POL-007"


# --- exact references / 正確な参照 ---


def test_exact_reference_in_the_question_puts_keyword_hits_first():
    """With a token or an ID in the question, keyword hits keep their places and vector hits fill the rest.

    質問にトークンや ID があると、キーワードでの結果がその順のまま先に並び、残りをベクトルでの結果が埋める。
    ふつうの質問では、2つを順位で合わせる。
    """
    keyword, vector = ["k1", "k2"], ["k2", "v1", "v2"]

    with_token = merge("complaints that mention EML_qgxcfr3mud4i3mgx", keyword, vector, 4)
    with_id = merge("what is on file for CB-77812", keyword, vector, 4)
    ordinary = merge("when is a refund approved", keyword, vector, 4)
    without_vectors = merge("when is a refund approved", keyword, None, 4)

    assert [item for item, _ in with_token] == ["k1", "k2", "v1", "v2"]
    assert [item for item, _ in with_id] == ["k1", "k2", "v1", "v2"]
    assert [item for item, _ in ordinary] == ["k2", "k1", "v1", "v2"]
    assert [item for item, _ in without_vectors] == ["k1", "k2"]


def test_search_by_a_token_finds_the_complaint_that_holds_it(indexed):
    """The payoff of consistent tokens: asking for a token finds the texts that mention that value.

    A chunk that holds the token itself comes before every chunk that only shares common words.

    一貫したトークンの見返り: トークンで尋ねると、その値に触れている文章が見つかる。

    トークンそのものを持つチャンクは、ありふれた語が重なるだけのチャンクより、必ず先に来る。
    """
    token = indexed.app.execute(
        "SELECT (regexp_matches(body, 'EML_[a-z2-7]{16}'))[1] FROM documents "
        "WHERE kind = 'complaint' AND body ~ 'EML_[a-z2-7]{16}' ORDER BY doc_id LIMIT 1"
    ).fetchone()[0]

    result = Retriever(indexed.index, indexed.embedder).search(
        indexed.app, f"complaints that mention {token}", audiences=EVERYONE, kinds=["complaint"]
    )
    holds_it = [token in hit.text for hit in result.hits]

    assert holds_it[0]
    assert holds_it == sorted(holds_it, reverse=True)


# --- filters: reason code, payment method, days / 絞り込み: reason code、支払い方法、日 ---

LABELLED = """
SELECT c.chunk_id, c.kind, c.reason_code, c.payment_method, c.document_date, x.reason_code, x.payment_method,
       (d.received_at AT TIME ZONE 'UTC')::date
FROM chunks c LEFT JOIN documents d USING (doc_id) LEFT JOIN disputes x ON x.dispute_id = d.dispute_id
"""


def labels(connection) -> dict:
    """The labels of every chunk: chunk ID to (reason code, payment method, day).

    すべてのチャンクの metadata: チャンクの ID から（reason code、支払い方法、日）へ。
    """
    rows = connection.execute("SELECT chunk_id, reason_code, payment_method, document_date FROM chunks")
    return {chunk_id: tuple(rest) for chunk_id, *rest in rows}


def test_chunk_carries_the_reason_code_and_payment_method_of_its_dispute_and_the_day_of_its_document(indexed):
    """Evidence has all three labels, a complaint only the day, a policy none.

    evidence には metadata が3つとも付き、苦情には日だけが付き、ポリシーには何も付かない。
    """
    rows = indexed.app.execute(LABELLED).fetchall()
    by_kind = {kind: [row for row in rows if row[1] == kind] for kind in ("evidence", "complaint", "policy")}

    assert all(row[2:5] == row[5:8] and None not in row[2:5] for row in by_kind["evidence"])
    assert all(row[2:4] == (None, None) and row[4] == row[7] and row[4] for row in by_kind["complaint"])
    assert all(row[2:5] == (None, None, None) for row in by_kind["policy"])
    assert min(len(found) for found in by_kind.values()) > 10


def test_search_narrowed_by_reason_code_payment_method_or_days_returns_only_what_matches(indexed):
    """Each filter alone and all together, with and without vectors: every hit has the value asked for.

    絞り込みを1つずつ、そして全部まとめて当てる。ベクトルの側がある場合とない場合の両方で、
    どの結果も、頼んだ値を持っている。
    """
    reason, method, day = indexed.app.execute(
        "SELECT reason_code, payment_method, document_date FROM chunks WHERE kind = 'evidence' "
        "GROUP BY 1, 2, 3 ORDER BY count(*) DESC, 1, 2, 3 LIMIT 1"
    ).fetchone()
    known = labels(indexed.app)
    question = "proof that the order was delivered to the customer"

    for retriever in (Retriever(indexed.index, indexed.embedder), Retriever(None, None)):
        for narrowed, place, wanted in (
            ({"reason_code": reason}, 0, reason),
            ({"payment_method": method}, 1, method),
            ({"date_from": day, "date_to": day}, 2, day),
        ):
            hits = retriever.search(indexed.app, question, audiences=EVERYONE, limit=20, **narrowed).hits
            assert hits and {known[hit.chunk_id][place] for hit in hits} == {wanted}, narrowed
        together = retriever.search(
            indexed.app, question, audiences=EVERYONE, limit=20, reason_code=reason, payment_method=method,
            date_from=day, date_to=day,
        ).hits  # fmt: skip
        assert together and {known[hit.chunk_id] for hit in together} == {(reason, method, day)}


def test_both_sides_of_the_search_are_narrowed_not_only_one(indexed):
    """The keyword ranking and the vector ranking each hold only chunks with the reason code asked for.

    Were one side left unfiltered, its chunks would enter the merged result through that side.

    キーワードの順位表にも、ベクトルの順位表にも、頼んだ reason code のチャンクしか入っていない。

    片方を絞り込まずにおくと、その側のチャンクが、そこを通って、合わせた結果に入ってしまう。
    """
    reason = indexed.app.execute(
        "SELECT min(reason_code) FROM chunks WHERE reason_code IS NOT NULL"
    ).fetchone()[0]
    known = labels(indexed.app)
    question = "proof that the order was delivered"

    by_keyword = keyword_search(indexed.app, question, NO_FILTER | {"reason_code": reason}, 30)
    vector = indexed.embedder.embed([question])[0]
    by_vector = indexed.index.search(vector, audiences=list(EVERYONE), reason_code=reason)

    assert by_keyword and {known[chunk_id][0] for chunk_id in by_keyword} == {reason}
    assert by_vector and {known[chunk_id][0] for chunk_id in by_vector} == {reason}


def test_filter_by_a_field_leaves_out_documents_that_do_not_have_it(indexed):
    """A question a policy answers, narrowed by payment method or by a day, returns no policy.

    ポリシーが答えになる質問でも、支払い方法や日で絞り込むと、ポリシーは返らない。
    """
    retriever = Retriever(indexed.index, indexed.embedder)
    question = "which evidence is needed for a delivery dispute"
    first, last = indexed.app.execute("SELECT min(document_date), max(document_date) FROM chunks").fetchone()

    unfiltered = retriever.search(indexed.app, question, audiences=EVERYONE, limit=20).hits
    by_method = retriever.search(
        indexed.app, question, audiences=EVERYONE, limit=20, payment_method="card"
    ).hits
    by_days = retriever.search(
        indexed.app, question, audiences=EVERYONE, limit=20, date_from=first, date_to=last
    ).hits

    assert "policy" in {hit.kind for hit in unfiltered}
    assert by_method and {hit.kind for hit in by_method} == {"evidence"}
    assert by_days and "policy" not in {hit.kind for hit in by_days}


def test_label_that_changed_is_replaced_on_the_point_without_embedding_the_text_again(indexed):
    """A dispute's reason code is corrected: its chunks are relabelled, in the table and beside their vectors.

    The text did not change, so nothing is embedded again: the embedder is not called at all.

    dispute の reason code が訂正された: そのチャンクの metadata を、表でも、ベクトルの隣でも、付け直す。

    文章は変わっていないので、ベクトルは作り直さない: embedding の部品は、1回も呼ばれない。
    """

    class Counting:
        """An embedder that counts the texts it is given. / 渡された文章の数を数える embedding の部品。"""

        name, size = indexed.embedder.name, indexed.embedder.size
        texts = 0

        def embed(self, texts):
            """Count, then embed. / 数えてから、ベクトルにする。"""
            Counting.texts += len(texts)
            return indexed.embedder.embed(texts)

    owner = indexed.owner
    dispute_id, mine = owner.execute(
        "SELECT dispute_id, array_agg(chunk_id) FROM chunks WHERE kind = 'evidence' "
        "GROUP BY 1 ORDER BY 1 LIMIT 1"
    ).fetchone()
    owner.execute("UPDATE disputes SET reason_code = 'CORRECTED' WHERE dispute_id = %s", (dispute_id,))

    chunks = sync_chunks(owner)
    vectors = sync_vectors(owner, indexed.index, Counting())
    on_points = indexed.index.labels()
    found = Retriever(indexed.index, indexed.embedder).search(
        owner, "order", audiences=EVERYONE, limit=20, reason_code="CORRECTED"
    )
    owner.rollback()
    restored = sync_vectors(indexed.app, indexed.index, indexed.embedder)

    assert (chunks["relabelled"], chunks["changed"], chunks["added"]) == (len(mine), 0, 0)
    assert (vectors["relabelled"], vectors["written"]) == (len(mine), 0) and Counting.texts == 0
    assert {on_points[chunk_id]["reason_code"] for chunk_id in mine} == {"CORRECTED"}
    assert found.hits and {hit.chunk_id for hit in found.hits} <= set(mine)
    assert (restored["relabelled"], restored["written"]) == (len(mine), 0)
    assert status(indexed.app, indexed.index)["in_sync"]


def test_real_vector_database_narrows_by_reason_code_payment_method_and_days(indexed, real):
    """On the real server, with its own filter indexes: the nearest points all carry the labels asked for.

    本物のサーバーで、サーバー自身の絞り込み用の索引を使って確かめる:
    近い点は、どれも頼んだ metadata を持っている。
    """
    index, embedder, _ = real
    reason, method, day = indexed.app.execute(
        "SELECT reason_code, payment_method, document_date FROM chunks WHERE kind = 'evidence' "
        "GROUP BY 1, 2, 3 ORDER BY count(*) DESC, 1, 2, 3 LIMIT 1"
    ).fetchone()
    known = labels(indexed.app)
    vector = embedder.embed(["proof that the order was delivered"])[0]

    found = index.search(
        vector,
        audiences=list(EVERYONE),
        reason_code=reason,
        payment_method=method,
        date_from=day,
        date_to=day,
    )
    later = index.search(vector, audiences=list(EVERYONE), date_from=day)

    assert found and {known[chunk_id] for chunk_id in found} == {(reason, method, day)}
    assert later and min(known[chunk_id][2] for chunk_id in later) >= day
