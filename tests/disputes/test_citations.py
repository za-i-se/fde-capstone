"""Checking claims against the documents they cite: pure functions.

主張を、出典にした文書と突き合わせる部分のテスト: 純粋な関数だけ。
"""

from riskcopilot.disputes.citations import NO_SOURCE, UNKNOWN_SOURCE, UNSUPPORTED, check, facts_in

SOURCES = {
    "evidence:EV-1": (
        "Order number: ORD-1950417\nAmount charged: Rs. 17,900.01\nCustomer: NAM_jviwysfy2aosuff2"
    ),
    "evidence:EV-2": "Delivered: 16 Nov 2026 18:56 UTC\nTracking number: TRK7787321375",
}


def test_facts_are_tokens_ids_and_numbers():
    """Tokens, IDs and numbers of two or more digits are facts; single digits and words are not.

    トークン、ID、2桁以上の数は「事実」。1桁の数と言葉は、そうではない。
    """
    facts = facts_in(
        "Order ORD-1950417 for 17,900.01 INR to NAM_jviwysfy2aosuff2 in 2 parcels on 16 Nov 2026"
    )

    assert facts == {"ORD-1950417", "17900.01", "NAM_jviwysfy2aosuff2", "16", "2026"}
    assert facts_in("The parcel was handed over at the address.") == set()


def test_claim_whose_values_are_in_its_source_is_kept():
    """A claim that repeats what its source says passes, with or without thousands separators.

    出典に書かれていることを繰り返す主張は、通る。桁区切りがあってもなくても同じ。
    """
    (claim,) = check([("Order ORD-1950417 was charged 17900.01.", ["evidence:EV-1"])], SOURCES)

    assert claim.kept
    assert claim.sources == ("evidence:EV-1",)


def test_claim_may_draw_on_several_sources():
    """Each value has to be in at least one of the cited sources, not in all of them.

    それぞれの値は、挙げた出典のどれか1つにあればよい。すべてにある必要はない。
    """
    text = "Order ORD-1950417 was delivered on 16 Nov 2026 under TRK7787321375."
    (claim,) = check([(text, ["evidence:EV-1", "evidence:EV-2"])], SOURCES)

    assert claim.kept


def test_claim_with_a_value_its_source_does_not_contain_is_refused():
    """A made-up amount, or a value that stands in another document than the one cited, fails.

    作り出した金額や、出典にした文書ではなく別の文書にある値は、通らない。
    """
    invented, misplaced = check(
        [
            ("The customer was refunded 99,999.99 already.", ["evidence:EV-1"]),
            ("The parcel TRK7787321375 was delivered.", ["evidence:EV-1"]),
        ],
        SOURCES,
    )

    assert (invented.reason, invented.unsupported) == (UNSUPPORTED, ("99999.99",))
    assert (misplaced.reason, misplaced.unsupported) == (UNSUPPORTED, ("TRK7787321375",))
    assert not invented.kept


def test_claim_without_a_source_or_with_an_unknown_one_is_refused():
    """No source, or a source that was never handed to the model, fails whatever the text says.

    出典がない主張や、モデルに渡していない文書を出典にした主張は、文が何であれ通らない。
    """
    none, unknown = check(
        [("The order was delivered.", []), ("The order was delivered.", ["evidence:EV-404"])], SOURCES
    )

    assert none.reason == NO_SOURCE
    assert unknown.reason == UNKNOWN_SOURCE


def test_an_id_in_a_claim_may_be_the_id_of_its_source():
    """Naming the cited document itself ("policy POL-001") needs no further support.

    出典にした文書そのものの名前（"policy POL-001"）を挙げるのに、追加の裏づけは要らない。
    """
    sources = {
        "policy:POL-001#1": "A goods not received dispute needs an order confirmation and a delivery proof."
    }
    (claim,) = check(
        [("POL-001 requires a delivery proof for this category.", ["policy:POL-001#1"])], sources
    )

    assert claim.kept
