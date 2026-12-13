"""The two pure parts of the method comparison: BM25 scoring and the diversity step.

方法の比較のうち、純粋な部分2つのテスト: BM25 の点数付けと、多様性の段。
"""

import numpy as np

from training.retrieval_comparison import Bm25, merged, mmr


def test_bm25_prefers_the_rare_word_and_the_shorter_chunk():
    """A chunk with the rare word beats one with the common word; of two equal ones the shorter wins.

    珍しい語を持つチャンクは、ありふれた語を持つチャンクに勝つ。同じ内容なら、短いほうが勝つ。
    """
    chunks = [{"card": 1, "cvv": 1}, {"card": 1, "refund": 1}, {"card": 1, "refund": 1}, {"card": 3}]
    index = Bm25(chunks, lengths=[2, 2, 40, 3])

    scores = index.scores(["cvv", "card"])
    refund = index.scores(["refund"])

    assert int(np.argmax(scores)) == 0
    assert refund[1] > refund[2] > 0
    assert refund[0] == refund[3] == 0


def test_bm25_does_not_count_a_repeated_word_in_full():
    """Three occurrences are worth more than one, and less than three times as much.

    3回の出現は、1回より価値があるが、3倍までは行かない。
    """
    index = Bm25([{"card": 1, "x": 2}, {"card": 3}, {"other": 3}], lengths=[3, 3, 3])

    once, thrice, never = index.scores(["card"])

    assert never == 0
    assert once < thrice < 3 * once
    assert index.scores(["unknown"]).sum() == 0


def test_mmr_passes_over_a_near_copy_of_what_it_already_picked():
    """Of two almost identical top hits, only one is taken before a different one.

    ほとんど同じ上位2件があっても、1件だけ取り、次は別のものを取る。
    """
    vectors = {"a": np.array([1.0, 0.0]), "a_copy": np.array([1.0, 0.0]), "b": np.array([0.0, 1.0])}
    ranked = [("a", 1.0), ("a_copy", 0.99), ("b", 0.7)]

    assert mmr(ranked, vectors, limit=2) == ["a", "b"]
    assert mmr(ranked, vectors, limit=3) == ["a", "b", "a_copy"]
    assert mmr(ranked, vectors, limit=2, trade=1.0) == ["a", "a_copy"]
    assert mmr([], vectors, limit=2) == []


def test_each_way_of_merging_orders_the_hits_as_described():
    """Fusion favours what both found; doubling the vector side favours it; vector-first keeps its order.

    順位で合わせると、両方が見つけたものが上になる。ベクトルを2倍に数えると、ベクトルの側が上になる。
    「ベクトルを先に」は、ベクトルの順をそのまま保つ。
    """
    keyword, vector = ["k1", "both"], ["v1", "both"]

    assert [item for item, _ in merged("rrf", keyword, vector, 3)] == ["both", "k1", "v1"]
    assert [item for item, _ in merged("rrf_vector_x2", keyword, vector, 3)] == ["both", "v1", "k1"]
    assert [item for item, _ in merged("vector_first", keyword, vector, 3)] == ["v1", "both", "k1"]
