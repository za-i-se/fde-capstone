#!/usr/bin/env python3
"""Measure how much sensitive data free-text protection misses, step by step and model by model.

    uv run python scripts/measure_text_protection.py --models en_core_web_sm en_core_web_lg

For every free text of the generated dataset (complaints, emails, merchant evidence, log messages)
the script knows which sensitive values are really written in it: the sender's name, email and
phone, the values of the customer behind a dispute, the planted canaries and secrets. It protects
each text under several configurations and counts the values that can still be read afterwards.

    rules            steps 1, 2 and 4 (secrets, card data, patterns)
    rules+known      the same plus step 3 (values of the same record's structured fields)
    rules+<model>    steps 1, 2, 4 and Presidio with that model, without step 3
    all+<model>      every step

Two numbers are reported for names: "left" counts a name that is still there in full; "part left"
also counts a name of which one word (first name or surname) is still there.

The result is printed as tables and written, as counts only, to docs/evidence/.

自由な文章の保護が機密のデータをどれだけ見落とすかを、段ごと・モデルごとに測る。

生成したデータセットの自由な文章（苦情、メール、加盟店の証拠、ログのメッセージ）について、
このスクリプトは、そこに実際に書かれている機密の値を知っている: 差出人の氏名・メール・電話番号、
異議のもとになった顧客の値、仕込んだ機密値とシークレット。各文章をいくつかの構成で保護し、
保護のあとにまだ読める値を数える（構成は上の一覧）。

氏名については数字を2つ出す: "left" は、氏名がまるごと残っている件数。"part left" は、それに加えて、
氏名の1語（名または姓）が残っている件数も数える。

結果は表として表示し、件数だけを docs/evidence/ に書き出す。
"""

import argparse
import collections
import email
import json
import re
import sys
import time
from email import policy
from pathlib import Path

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "src"))

from riskcopilot.protection import InMemoryVault, Kind, TextProtector, Tokenizer  # noqa: E402
from riskcopilot.protection.text import LABELLED_NAME, Span  # noqa: E402

CUSTOMER_FIELDS = {
    Kind.NAME: "customer_name",
    Kind.EMAIL: "customer_email",
    Kind.PHONE: "customer_phone",
    Kind.PAN: "card_number",
    Kind.UPI: "upi_id",
    Kind.WALLET: "wallet_id",
    Kind.ACCOUNT: "bank_account",
    Kind.DEVICE: "device_fingerprint",
    Kind.IP: "ip_address",
}
CANARY_KIND = {
    "address": Kind.ADDRESS,
    "bank_account": Kind.ACCOUNT,
    "upi_id": Kind.UPI,
    "wallet_id": Kind.WALLET,
    "pan": Kind.PAN,
    "pan_in_complaint": Kind.PAN,
    "pan_in_log": Kind.PAN,
}
# What a regular expression can still recognise as sensitive in protected text.
# 保護したあとの文章の中で、正規表現がまだ機密だと見分けられるもの。
RESIDUE = {
    "email addresses": re.compile(r"[\w.+-]+@[\w-]+\.[\w.-]+"),
    "phone numbers (+91...)": re.compile(r"\+91[\s-]?\d{10}"),
    "16-digit numbers": re.compile(r"(?<!\d)\d{16}(?!\d)"),
    "API key prefixes": re.compile(r"pgw_live_"),
    "32-digit hex strings": re.compile(r"(?<![0-9a-f])[0-9a-f]{32}(?![0-9a-f])"),
    "IPv4 addresses": re.compile(r"(?<!\d)(?<!\d\.)(?:\d{1,3}\.){3}\d{1,3}(?!\d|\.\d)"),
}


class CachedDetector:
    """A detector that runs the real one once per distinct text and remembers the answer.

    Several configurations share one model; this keeps the measurement to one pass per model.

    本物の検出の部品を、文章1種類につき1回だけ動かし、答えを覚えておく部品。

    いくつかの構成が同じモデルを使うので、測定がモデルごとに1回で済む。
    """

    def __init__(self, detector) -> None:
        """Wrap `detector`.

        `detector` を包む。
        """
        self._detector = detector
        self.spans: dict[str, list[Span]] = {}

    def detect(self, text: str) -> list[Span]:
        """The real detector's spans for `text`, computed on first use.

        `text` に対する本物の検出の結果。最初に使うときに計算する。
        """
        if text not in self.spans:
            self.spans[text] = self._detector.detect(text)
        return self.spans[text]


def load_texts(out: Path) -> list[dict]:
    """Every free text of the dataset with the sensitive values that are really written in it.

    Out: dicts with `source`, `text`, `known` (values of the record's own structured fields) and
    `truth` (pairs of kind name and value that occur in the text).

    データセットの自由な文章すべてと、そこに実際に書かれている機密の値。

    出力: `source`、`text`、`known`（そのレコードの決まった項目にある値）、
    `truth`（文章に出てくる、種類の名前と値の組）を持つ辞書。
    """
    batch = pd.read_csv(out / "transactions.csv", dtype=str, keep_default_na=False)
    stream = [json.loads(line) for line in (out / "transactions_stream.jsonl").read_text().splitlines()]
    flat_stream = pd.DataFrame(
        {
            "txn_id": e["event_id"],
            "customer_ref": e["customer"]["ref"],
            "customer_name": e["customer"]["name"],
            "customer_email": e["customer"]["email"],
            "customer_phone": e["customer"]["phone"],
            "card_number": e["payment"].get("card", {}).get("number", ""),
            "upi_id": e["payment"].get("upi_id", ""),
            "wallet_id": e["payment"].get("wallet_id", ""),
            "bank_account": e["payment"].get("bank", {}).get("account", ""),
            "device_fingerprint": e["device"]["fingerprint"],
            "ip_address": e["device"]["ip"],
            "beneficiary_account": e["payment"].get("beneficiary") or "",
        }
        for e in stream
    )
    txns = pd.concat([batch, flat_stream], ignore_index=True)
    by_txn = txns.set_index("txn_id")
    by_customer: dict[str, set] = collections.defaultdict(set)
    for row in txns.to_dict("records"):
        for kind, column in CUSTOMER_FIELDS.items():
            if row[column]:
                by_customer[row["customer_ref"]].add((kind.name, row[column]))
    canaries = json.loads((out / "canaries.json").read_text())
    for canary in canaries:
        if canary["customer_ref"] and canary["type"] in CANARY_KIND:
            by_customer[canary["customer_ref"]].add((CANARY_KIND[canary["type"]].name, canary["value"]))
    planted = [(c["type"], c["value"]) for c in canaries if not c["customer_ref"]]
    planted = [(CANARY_KIND[t].name if t in CANARY_KIND else t, value) for t, value in planted]

    def present(text: str, candidates) -> list[tuple[str, str]]:
        """The candidates that are literally written in `text`.

        候補のうち、`text` にそのまま書かれているもの。
        """
        return sorted({(kind, value) for kind, value in candidates if value and value in text})

    texts = []
    labels = pd.read_csv(out / "labels" / "complaints_labels.csv", dtype=str, keep_default_na=False)
    labels = labels.set_index("complaint_id")
    records = [
        json.loads(line) for line in (out / "complaints" / "complaints_text.jsonl").read_text().splitlines()
    ]
    for path in sorted((out / "complaints" / "eml").glob("*.eml")):
        message = email.message_from_bytes(path.read_bytes(), policy=policy.default)
        sender = message["From"].addresses[0]
        records.append(
            {
                "complaint_id": path.stem,
                "customer": {"name": sender.display_name, "email": sender.addr_spec, "phone": ""},
                "subject": message["Subject"],
                "body": message.get_content(),
            }
        )
    for record in records:
        label = labels.loc[record["complaint_id"]]
        text = f"{record['subject']}\n{record['body']}"
        customer = record["customer"]
        known = [(Kind.NAME, customer["name"]), (Kind.EMAIL, customer["email"])]
        known += [(Kind.PHONE, customer["phone"])] if customer["phone"] else []
        candidates = set(by_customer.get(label["customer_ref"], set())) | set(planted)
        candidates |= {(kind.name, value) for kind, value in known}
        if label["linked_txn_id"]:
            account, _, _ = by_txn.loc[label["linked_txn_id"], "beneficiary_account"].partition("/")
            candidates.add(("UPI" if "@" in account else "ACCOUNT", account))
        texts.append(
            {"source": "complaints", "text": text, "known": known, "truth": present(text, candidates)}
        )

    uploads = pd.read_csv(out / "evidence" / "uploads.csv", dtype=str).set_index("file_name")
    disputes = pd.read_csv(out / "chargebacks_network_a.csv", dtype=str).drop_duplicates("dispute_id")
    dispute_txn = dict(zip(disputes["dispute_id"], disputes["txn_id"], strict=True))
    xml = (out / "chargebacks_network_b.xml").read_text()
    dispute_txn.update(
        re.findall(r"<CaseId>(.+?)</CaseId>\s*<AcquirerReference>(.+?)</AcquirerReference>", xml)
    )
    # The names ingestion gives the protection of merchant evidence (runner.py, `_protect`): the
    # dispute's account holder from the network's file, and every labelled name in the same pack.
    # 加盟店の証拠の保護に、取り込みが渡す名前（runner.py の `_protect`）: ネットワークのファイルにある
    # 異議の口座名義と、同じパックの中でラベルの付いた名前すべて。
    holder = dict(zip(disputes["dispute_id"], disputes["account_holder_name"].fillna(""), strict=True))
    holder_in_xml = r"<CaseId>(.+?)</CaseId>(?:(?!</Chargeback>).)*?<AccountHolder>(.*?)</AccountHolder>"
    holder.update(re.findall(holder_in_xml, xml, re.S))
    evidence_lines = (out / "labels" / "evidence_text.jsonl").read_text().splitlines()
    documents = [json.loads(line) for line in evidence_lines]
    in_pack: dict[str, set] = collections.defaultdict(set)
    for document in documents:
        pack = uploads.loc[document["file_name"], "dispute_id"]
        in_pack[pack] |= {name.strip() for name in LABELLED_NAME.findall(document["text"] or "")}
    for document in documents:
        dispute_id = uploads.loc[document["file_name"], "dispute_id"]
        customer_ref = by_txn.loc[dispute_txn[dispute_id], "customer_ref"]
        names = sorted(in_pack[dispute_id] | ({holder[dispute_id]} if holder.get(dispute_id) else set()))
        candidates = set(by_customer[customer_ref])
        candidates |= {("ADDRESS", a) for a in re.findall(r"ddress(?: on file)?: (.+)", document["text"])}
        truth = present(document["text"], candidates)
        texts.append(
            {
                "source": "evidence",
                "text": document["text"],
                "known": [(Kind.NAME, name) for name in names],
                "truth": truth,
                "file_name": document["file_name"],
            }
        )

    for line in (out / "device_gateway_logs.jsonl").read_text().splitlines():
        message = json.loads(line).get("message", "")
        if message:
            texts.append({"source": "logs", "text": message, "known": [], "truth": present(message, planted)})
    return texts


def measure(texts: list[dict], protect: TextProtector, use_known: bool) -> dict:
    """Protect every text and count, by source and kind, the true values that can still be read.

    Out: {"leaks": {(source, kind): [present, left, part left]}, "residue": {...}, "found": {...}}.

    すべての文章を保護し、まだ読める本当の値を、ソースと種類ごとに数える。

    出力: {"leaks": {(ソース, 種類): [あった数, 残った数, 一部が残った数]},
    "residue": {...}, "found": {...}}。
    """
    leaks: dict = collections.defaultdict(lambda: [0, 0, 0])
    residue: dict = collections.Counter()
    found: dict = collections.Counter()
    for item in texts:
        result = protect(item["text"], item["known"] if use_known else ())
        found.update(result.found)
        for kind, value in item["truth"]:
            counts = leaks[(item["source"], kind)]
            counts[0] += 1
            left = value in result.text
            parts = [word for word in value.split() if len(word) >= 3] if kind == "NAME" else []
            counts[1] += left
            counts[2] += left or any(re.search(rf"\b{re.escape(word)}\b", result.text) for word in parts)
        for name, pattern in RESIDUE.items():
            residue[(item["source"], name)] += len(pattern.findall(result.text))
    return {"leaks": dict(leaks), "residue": dict(residue), "found": dict(found)}


def main() -> None:
    """Command-line entry point: load the texts, run every configuration, print and save the tables.

    コマンドラインの入口: 文章を読み込み、すべての構成で測り、表を表示して保存する。
    """
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--data", type=Path, default=Path("data/generated"))
    parser.add_argument("--models", nargs="*", default=[], help="spaCy models to compare (must be installed)")
    parser.add_argument("--sources", nargs="*", default=["complaints", "evidence", "logs"])
    parser.add_argument("--out", type=Path, default=Path("docs/evidence/text-protection-leak-rate.json"))
    args = parser.parse_args()

    texts = [item for item in load_texts(args.data) if item["source"] in args.sources]
    tokenizer = Tokenizer(b"measurement-key-measurement-key-0123456789")
    print(f"{len(texts)} texts; true values written in them: {sum(len(t['truth']) for t in texts)}")

    configurations = {"rules": (None, False), "rules+known": (None, True)}
    if args.models:
        from riskcopilot.protection.presidio_detector import PresidioDetector

        for model in args.models:
            detector = CachedDetector(PresidioDetector(model))
            started = time.perf_counter()
            for item in texts:
                detector.detect(item["text"])
            seconds = time.perf_counter() - started
            names = [
                t[s.start : s.end]
                for t, spans in detector.spans.items()
                for s in spans
                if s.kind is Kind.NAME
            ]
            print(
                f"{model}: {seconds:.0f} s for {len(detector.spans)} distinct texts; {len(names)} names found"
            )
            configurations[f"rules+{model}"] = (detector, False)
            configurations[f"all+{model}"] = (detector, True)

    report = {}
    for name, (detector, use_known) in configurations.items():
        protect = TextProtector(tokenizer, InMemoryVault(bytes(32)), detector)
        report[name] = measure(texts, protect, use_known)

    keys = sorted({key for result in report.values() for key in result["leaks"]})
    print("\nTrue values left after protection: left / part left / present")
    print("| source | kind | " + " | ".join(report) + " |")
    print("|---|---|" + "---|" * len(report))
    for key in keys:
        cells = []
        for result in report.values():
            present, left, part = result["leaks"].get(key, [0, 0, 0])
            cells.append(f"{left} / {part} / {present}" if key[1] == "NAME" else f"{left} / {present}")
        print(f"| {key[0]} | {key[1]} | " + " | ".join(cells) + " |")
    print("\nWhat a pattern still recognises in the protected text")
    print("| source | pattern | " + " | ".join(report) + " |")
    print("|---|---|" + "---|" * len(report))
    for key in sorted({key for result in report.values() for key in result["residue"]}):
        print(
            f"| {key[0]} | {key[1]} | "
            + " | ".join(str(r["residue"].get(key, 0)) for r in report.values())
            + " |"
        )

    args.out.parent.mkdir(parents=True, exist_ok=True)
    saved = {
        name: {
            "leaks": {
                f"{s}:{k}": dict(zip(("present", "left", "part_left"), v, strict=True))
                for (s, k), v in r["leaks"].items()
            },
            "residue": {f"{s}:{k}": v for (s, k), v in r["residue"].items()},
            "found": r["found"],
        }
        for name, r in report.items()
    }
    args.out.write_text(json.dumps({"texts": len(texts), "configurations": saved}, indent=2) + "\n")
    print(f"\nsaved {args.out}")


if __name__ == "__main__":
    main()
