"""The summary of a ring: what the copilot and the console get instead of the transactions.

A ring of 340 transactions is handed over as a few hundred characters: how many customers,
merchants and alerts, over what time, and the evidence for each link. The model never receives a
dump of transactions (TOK-01), and the summary holds tokens, IDs and numbers only, so there is
nothing in it to leak.

The evidence sentences are built here from the counts, by fixed templates. They are facts from
the data, not text written by a model.

不正グループの要約: コパイロットと画面が、取引の代わりに受け取るもの。

取引 340 件のグループは、数百文字で渡す: 顧客・加盟店・アラートの数、時間の幅、つながりごとの証拠。
モデルが取引の一覧を受け取ることはない（TOK-01）。要約に入るのは、トークン、ID、数字だけなので、
漏れるものがない。

証拠の文は、ここで、件数から決まった型で組み立てる。データの事実であって、モデルが書いた文ではない。
"""

from collections import Counter
from statistics import median

from riskcopilot.correlation.rings import Ring, Txn

TOP = 5


def summarise(ring: Ring, transactions: dict[str, Txn]) -> dict:
    """The summary of one ring. In: the ring and all transactions by ID. Out: a JSON-ready dict.

    不正グループ1つの要約。入力: グループと、ID ごとの全取引。出力: そのまま JSON にできる辞書。
    """
    txns = sorted((transactions[txn_id] for txn_id in ring.txn_ids), key=lambda t: t.occurred_at)
    first, last = txns[0].occurred_at, txns[-1].occurred_at
    merchants = Counter(t.merchant_id for t in txns)
    card_ranges = Counter(t.card_bin for t in txns if t.card_bin)
    by_kind: dict[str, list] = {}
    for link in ring.links:
        by_kind.setdefault(link.kind, []).append(link)
    return {
        "ring_id": ring.ring_id,
        "customers": len(ring.customers),
        "transactions": len(txns),
        "alerts": sum(t.alerted for t in txns),
        "merchants": len(merchants),
        "first_seen": first.isoformat(),
        "last_seen": last.isoformat(),
        "duration_minutes": round((last - first).total_seconds() / 60),
        "amount_total": round(sum(t.amount for t in txns), 2),
        "amount_median": round(median(t.amount for t in txns), 2),
        "transaction_types": dict(Counter(t.txn_type for t in txns).most_common()),
        "card_ranges": [card_range for card_range, _ in card_ranges.most_common(TOP)],
        "top_merchants": [{"merchant_id": m, "transactions": n} for m, n in merchants.most_common(TOP)],
        "links": {kind: len(found) for kind, found in sorted(by_kind.items())},
        "evidence": _evidence(by_kind, card_ranges),
    }


def _evidence(by_kind: dict[str, list], card_ranges: Counter) -> list[str]:
    """One sentence of evidence per kind of link, from the counts.

    つながりの種類ごとに、件数から作った証拠の文を1つ。
    """
    sentences = []
    if found := by_kind.get("shared_device"):
        most = max(link.detail["customers_in_7_days"] for link in found)
        sentences.append(
            f"{len(found)} devices were each used by 4 or more customers within 7 days "
            f"(up to {most} customers on one device)."
        )
    if found := by_kind.get("device_family"):
        devices = sum(link.detail["devices"] for link in found)
        sentences.append(f"{devices} devices have fingerprints that start alike (one device family).")
    if found := by_kind.get("declines_burst"):
        peak = max(link.detail["declines_in_30_minutes"] for link in found)
        sentences.append(f"Up to {peak} payments were declined within 30 minutes from one subnet.")
    if found := by_kind.get("mule_beneficiary"):
        most = max(link.detail["senders_in_7_days"] for link in found)
        sentences.append(
            f"{len(found)} receiving accounts each received transfers from 10 or more customers "
            f"within 7 days (up to {most} senders to one account)."
        )
    for link in by_kind.get("contact_family", []):
        what = "email addresses" if link.detail["look_alike"] == "email" else "phone numbers"
        sentences.append(f"{link.detail['customers']} customers registered with look-alike {what}.")
    if 0 < len(card_ranges) <= 3 and sum(card_ranges.values()) >= 20:
        sentences.append(
            f"The cards come from {len(card_ranges)} card ranges: {', '.join(sorted(card_ranges))}."
        )
    return sentences
