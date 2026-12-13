"""The per-field rules, tested on single records and on every structured source of the small dataset.

項目ごとの規則を、レコード1件と、小さいデータセットの決まった形のソース全部で確かめる。
"""

import json
import logging
from xml.etree import ElementTree as ET

import pandas as pd
import pytest

from riskcopilot.config import Settings
from riskcopilot.protection import (
    RULES,
    VAULTED,
    Kind,
    UnprotectedFieldError,
    build_protector,
    withhold_text,
)
from riskcopilot.protection.records import flatten

CARD_ROW = {
    "txn_id": "T-0000001",
    "timestamp": "2026-11-01T00:00:10Z",
    "amount": "1200.50",
    "currency": "INR",
    "payment_method": "card",
    "txn_type": "payment",
    "txn_kind": "purchase",
    "refund_of": "",
    "card_number": "4226059266691076",
    "card_expiry": "04/28",
    "card_cvv": "564",
    "upi_id": "",
    "wallet_id": "",
    "bank_account": "",
    "ifsc": "",
    "customer_ref": "CUST-12345678",
    "customer_name": "Vedant Doctor",
    "customer_email": "vedant.doctor62542@mail.example",
    "customer_phone": "+918946840087",
    "merchant_id": "M-20025",
    "device_fingerprint": "ad5f1f8c8b9323102c982f3a95e7159c",
    "ip_address": "100.96.236.43",
    "beneficiary_account": "933139217795/KAVB0975257",
}


def xml_record(case: ET.Element) -> dict:
    """One <Chargeback> element as a flat record: text by element name, attributes as "Element@name".

    <Chargeback> 要素1つを平らなレコードにする: 文字は要素名で、属性は "要素@名前" で入れる。
    """
    record = {}
    for child in case:
        if child.text is not None:
            record[child.tag] = child.text
        record.update({f"{child.tag}@{name}": value for name, value in child.attrib.items()})
    return record


@pytest.fixture(scope="module")
def sources(out, batch, stream):
    """Every structured source of the small dataset as (rule table name, list of clear records).

    小さいデータセットの決まった形のソースすべて。（規則の表の名前、平文のレコードのリスト）の組。
    """

    def lines(name: str) -> list[dict]:
        """A JSON-lines file of the dataset as a list of records.

        データセットの JSON lines のファイルを、レコードのリストとして読む。
        """
        return [json.loads(line) for line in (out / name).read_text(encoding="utf-8").splitlines()]

    def table(name: str) -> list[dict]:
        """A CSV file of the dataset as a list of records of strings.

        データセットの CSV ファイルを、文字列のレコードのリストとして読む。
        """
        return pd.read_csv(out / name, dtype=str, keep_default_na=False).to_dict("records")

    xml = ET.parse(out / "chargebacks_network_b.xml").getroot()  # noqa: S314 - written by our generator
    return [
        ("transactions_csv", batch.to_dict("records")),
        ("transactions_stream", stream),
        ("chargebacks_network_a", table("chargebacks_network_a.csv")),
        ("chargebacks_network_b", [xml_record(case) for case in xml]),
        ("device_gateway_logs", lines("device_gateway_logs.jsonl")),
        ("complaints_text", lines("complaints/complaints_text.jsonl")),
        ("merchants", table("reference/merchants.csv")),
    ]


def test_card_row_keeps_what_analysis_needs_and_nothing_else(protector, vault):
    """The card number becomes a token with BIN and last four; CVV and expiry are gone (SEC-10, SEC-11).

    カード番号は、BIN と下4桁つきのトークンになる。CVV と有効期限はなくなる（SEC-10、SEC-11）。
    """
    result = protector.protect("transactions_csv", CARD_ROW)
    fields = result.fields

    assert fields["card_number"].startswith("PAN_")
    assert (fields["card_number_bin"], fields["card_number_last4"]) == ("422605", "1076")
    assert "card_cvv" not in fields
    assert "card_expiry" not in fields
    assert [event.kind for event in result.events] == ["cvv_removed"]
    assert fields["ip_address_subnet"].startswith("NET_")
    assert (fields["txn_id"], fields["amount"], fields["merchant_id"]) == ("T-0000001", "1200.50", "M-20025")
    assert fields["upi_id"] == ""
    assert result.masks[fields["card_number"]] == "422605******1076"
    assert fields["card_number"] not in vault
    assert vault.reveal(fields["customer_email"]) == "vedant.doctor62542@mail.example"


def test_no_clear_value_of_the_row_is_left(protector):
    """After protection, none of the sensitive values of the row can be found in the result.

    保護のあと、その行の機密の値は、結果のどこにも見つからない。
    """
    result = protector.protect("transactions_csv", CARD_ROW)
    kept = json.dumps([result.fields, result.masks])

    for name in ("card_number", "card_cvv", "customer_name", "customer_email", "customer_phone"):
        assert CARD_ROW[name] not in kept
    for name in ("device_fingerprint", "ip_address", "beneficiary_account"):
        assert CARD_ROW[name] not in kept
    assert "933139217795" not in kept


def test_beneficiary_is_split_into_account_and_ifsc(protector, tokenizer):
    """A receiving account gets the same token as the same account number seen on its own.

    受け取り口座のトークンは、同じ口座番号が単独で出てきたときのトークンと同じになる。
    """
    fields = protector.protect("transactions_csv", CARD_ROW).fields

    assert fields["beneficiary_account"] == tokenizer.token(Kind.ACCOUNT, "933139217795")
    assert fields["beneficiary_account_ifsc"] == tokenizer.token(Kind.IFSC, "KAVB0975257")
    assert fields["beneficiary_account_ifsc_bank"] == "KAVB"

    upi = protector.protect("transactions_csv", CARD_ROW | {"beneficiary_account": "acct046689@quickupi"})
    assert upi.fields["beneficiary_account"] == tokenizer.token(Kind.UPI, "acct046689@quickupi")


def test_instrument_follows_the_payment_method(protector, tokenizer):
    """A network file's account number is a card, a UPI ID, a wallet or an account, by payment method.

    ネットワークのファイルの account_number は、決済手段しだいで、カード・UPI・ウォレット・口座になる。
    """
    row = {"dispute_id": "CB-1", "payment_method": "card", "account_number": "4226059266691076"}
    card = protector.protect("chargebacks_network_a", row).fields
    upi = protector.protect(
        "chargebacks_network_a", row | {"payment_method": "upi", "account_number": "a.b@paywave"}
    ).fields

    assert card["account_number"] == tokenizer.token(Kind.PAN, "4226059266691076")
    assert card["account_number_last4"] == "1076"
    assert upi["account_number"] == tokenizer.token(Kind.UPI, "a.b@paywave")


def test_instrument_of_an_unknown_method_is_removed(protector):
    """If the payment method is unknown, the value is not kept in any form and an event is raised.

    決済手段が分からなければ、その値はどの形でも残さず、イベントを出す。
    """
    row = {"dispute_id": "CB-1", "payment_method": "crypto", "account_number": "4226059266691076"}
    result = protector.protect("chargebacks_network_a", row)

    assert "account_number" not in result.fields
    assert [event.kind for event in result.events] == ["unknown_instrument_removed"]


def test_field_without_a_rule_stops_the_record(protector):
    """A new, unknown field is an error, and the error does not repeat the field's value.

    知らない新しい項目はエラーになる。エラーには、その項目の値は入らない。
    """
    with pytest.raises(UnprotectedFieldError) as error:
        protector.protect("transactions_csv", CARD_ROW | {"mother_maiden_name": "Quillfeather"})

    assert error.value.field_name == "mother_maiden_name"
    assert "Quillfeather" not in str(error.value)


def test_free_text_is_withheld_until_the_text_protector_exists(protector):
    """A free-text field does not pass through in clear; for now it is replaced by a marker.

    自由な文章の項目は、平文のままでは通らない。今は、目印に置き換える。
    """
    event = {"event_id": "E-1", "source": "gateway", "message": "card 4226059266691076 cvv 564 failed"}
    fields = protector.protect("device_gateway_logs", event).fields

    assert "4226059266691076" not in fields["message"]
    assert fields["message"].startswith("[text withheld")


def test_text_protector_receives_the_known_values_of_the_record(tokenizer, vault):
    """The text protector is told the sensitive values of the same record, to find them in the text.

    文章を保護する部品には、同じレコードの機密の値が渡される。文章の中でそれを探すため。
    """
    from riskcopilot.protection import Protector

    seen = {}

    def spy(text, known):
        """A text protector that remembers what it was given.

        渡されたものを覚えておく、文章を保護する部品の代役。
        """
        seen["known"] = list(known)
        return "safe"

    complaint = {
        "complaint_id": "CMP-1",
        "customer": {"name": "Vedant Doctor", "email": "v@mail.example", "phone": "+918946840087"},
        "body": "Call me on +918946840087. Vedant",
    }
    fields = Protector(tokenizer, vault, spy).protect("complaints_text", complaint).fields

    assert fields["body"] == "safe"
    assert (Kind.NAME, "Vedant Doctor") in seen["known"]
    assert (Kind.PHONE, "+918946840087") in seen["known"]


def test_flatten_gives_dotted_names():
    """A nested record becomes a flat one with dotted names.

    入れ子のレコードは、点でつないだ名前の平らなレコードになる。
    """
    assert flatten({"a": {"b": 1, "c": {"d": 2}}, "e": 3}) == {"a.b": 1, "a.c.d": 2, "e": 3}


def test_every_field_of_every_source_has_a_rule_and_no_canary_survives(
    sources, out, protector, vault, caplog
):
    """The whole small dataset goes through protection: every field is covered and nothing leaks.

    Checked places: the protected records, the masks, the bytes stored in the vault and the log
    output of the protection code (LEAK-03, LEAK-04).

    小さいデータセット全体を保護に通す: すべての項目に規則があり、何も漏れない。

    確かめる場所: 保護したレコード、マスク、保管庫に保存されたバイト列、
    保護のコードが出したログ（LEAK-03、LEAK-04）。
    """
    canaries = [canary["value"] for canary in json.loads((out / "canaries.json").read_text())]
    caplog.set_level(logging.DEBUG)
    kept = []
    cvv_events = 0
    for source, records in sources:
        for record in records:
            result = protector.protect(source, record)
            kept.append(json.dumps([result.fields, result.masks]))
            cvv_events += sum(event.kind == "cvv_removed" for event in result.events)
    everything = "\n".join(kept)
    stored = vault.ciphertexts()
    cvvs_in_data = sum(bool(r["card_cvv"]) for r in sources[0][1])
    cvvs_in_data += sum(bool(e["payment"].get("card", {}).get("cvv")) for e in sources[1][1])

    assert len(canaries) > 50
    assert [value for value in canaries if value in everything] == []
    assert [value for value in canaries if value.encode() in stored] == []
    assert [value for value in canaries if value in caplog.text] == []
    assert cvv_events == cvvs_in_data > 0
    assert len(vault) > 1000


def test_canary_customer_has_the_same_tokens_in_every_source(sources, out, protector):
    """One customer's email, card and device get the same tokens in transactions, disputes and logs.

    1人の顧客のメール、カード、端末は、取引・異議・ログのどれでも同じトークンになる。
    """
    canaries = pd.DataFrame(json.loads((out / "canaries.json").read_text()))
    by_source = dict(sources)

    def tokens(source: str, field_name: str, clear_field: str, value: str) -> set[str]:
        """The tokens that `field_name` gets in the records of `source` whose clear value is `value`.

        `source` のレコードのうち、平文の値が `value` のものについて、`field_name` に入るトークン。
        """
        hits = [r for r in by_source[source] if flatten(r).get(clear_field) == value]
        return {protector.protect(source, r).fields[field_name] for r in hits}

    emails = canaries[(canaries["type"] == "email")]["value"]
    pans = canaries[(canaries["type"] == "pan")]["value"]
    devices = canaries[(canaries["type"] == "device_fingerprint")]["value"]
    linked = {"email": 0, "pan": 0, "device": 0}
    for email in emails:
        seen = tokens("transactions_csv", "customer_email", "customer_email", email)
        seen |= tokens("transactions_stream", "customer.email", "customer.email", email)
        in_logs = tokens("device_gateway_logs", "username", "username", email)
        assert len(seen) == 1
        if in_logs:
            assert in_logs == seen
            linked["email"] += 1
    for pan in pans:
        seen = tokens("transactions_csv", "card_number", "card_number", pan)
        in_disputes = tokens("chargebacks_network_a", "account_number", "account_number", pan)
        in_disputes |= tokens("chargebacks_network_b", "Instrument", "Instrument", pan)
        assert len(seen) == 1
        if in_disputes:
            assert in_disputes == seen
            linked["pan"] += 1
    for device in devices:
        seen = tokens("transactions_csv", "device_fingerprint", "device_fingerprint", device)
        in_logs = tokens("device_gateway_logs", "device.fingerprint", "device.fingerprint", device)
        in_logs |= tokens(
            "device_gateway_logs", "client.device_fingerprint", "client.device_fingerprint", device
        )
        assert len(seen) == 1
        if in_logs:
            assert in_logs == seen
            linked["device"] += 1
    assert all(count > 0 for count in linked.values())


def test_ring_devices_still_share_a_subnet_after_protection(sources, out, protector):
    """Ring detection survives tokenisation: transactions of ring R2 still share few subnet tokens.

    トークン化しても不正グループは見つけられる: R2 の取引は、少数のサブネットトークンを共有したまま。
    """
    labels = pd.read_csv(out / "labels" / "transactions_labels.csv", dtype=str, keep_default_na=False)
    ring = set(labels.loc[labels["gt_ring_id"] == "R2", "txn_id"])
    rows = [r for r in dict(sources)["transactions_csv"] if r["txn_id"] in ring]
    events = [e for e in dict(sources)["transactions_stream"] if e["event_id"] in ring]
    subnets = {protector.protect("transactions_csv", r).fields["ip_address_subnet"] for r in rows}
    subnets |= {protector.protect("transactions_stream", e).fields["device.ip_subnet"] for e in events}
    clear = {".".join(r["ip_address"].split(".")[:3]) for r in rows}
    clear |= {".".join(e["device"]["ip"].split(".")[:3]) for e in events}

    assert len(rows) + len(events) == len(ring) > 0
    assert len(subnets) == len(clear) < len(ring) / 5


def test_only_reversible_kinds_reach_the_vault(sources, protector, vault):
    """After a whole source went through, the vault holds no card, device or IP token.

    ソース全体を通したあと、保管庫にはカード・端末・IP のトークンが1つもない。
    """
    for record in dict(sources)["transactions_csv"][:500]:
        protector.protect("transactions_csv", record)
    prefixes = {token.split("_")[0] for token in vault._entries}

    assert prefixes <= {kind.value for kind in VAULTED}
    assert "PAN" not in prefixes


def test_rule_tables_only_use_known_actions():
    """Every rule in every table is one of the six actions, and token rules name a kind.

    どの表のどの規則も、6つの動作のどれかで、token の規則には種類が指定されている。
    """
    for source, rules in RULES.items():
        for name, rule in rules.items():
            assert rule.action in {"keep", "drop", "token", "text", "instrument", "beneficiary"}, (
                source,
                name,
            )
            assert (rule.kind is not None) == (rule.action == "token"), (source, name)
            if rule.action == "instrument":
                assert rule.method_field in rules, (source, name)


def test_protector_cannot_be_built_without_keys():
    """There is no default key: without keys in the environment the protector refuses to start.

    既定の鍵はない。環境変数に鍵がなければ、保護の部品は起動を拒否する。
    """
    with pytest.raises(RuntimeError, match="TOKEN_HMAC_KEY"):
        build_protector(Settings(_env_file=None, token_hmac_key=None, vault_enc_key=None))


def test_protector_built_from_settings_does_not_show_its_keys():
    """Keys come from the settings, and printing the settings does not reveal them.

    鍵は設定から読む。設定を表示しても、鍵は出てこない。
    """
    settings = Settings(
        _env_file=None,
        token_hmac_key="k" * 48,  # noqa: S106 - a test key
        vault_enc_key="AAECAwQFBgcICQoLDA0ODxAREhMUFRYXGBkaGxwdHh8=",  # noqa: S106 - a test key
    )
    protector = build_protector(settings)

    assert protector.protect("merchants", {"merchant_id": "M-1"}).fields == {"merchant_id": "M-1"}
    assert "k" * 48 not in repr(settings)
    assert withhold_text("", []) == ""
