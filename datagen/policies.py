"""Internal risk policies: 20 manuscripts in datagen/policies/ rendered as PDFs.

The manuscripts are plain text files written by an LLM while this generator was developed, and
they are kept in the repository; no model is called when the dataset is built.

Every number a policy states comes from `POLICY_VALUES` below or from the dispute categories in
disputes.py. The policy is the source of truth for the application: the approval workflow (step 7)
must use the same numbers, and a test will compare the two.

Manuscript format (one file per policy):

    # Title
    Policy ID: POL-003          <- "Name: value" lines up to the first empty line
    Version: 2.1

    ## Section heading
    A paragraph is one line of text. {refund_no_approval_max} is replaced by a value.
    - a bullet point
    {evidence_table}            <- a line with only a table name is replaced by that table

社内のリスクポリシー: datagen/policies/ にある 20 本の原稿を PDF にする。

原稿は、この生成器を作るときに LLM が書いたテキストファイルで、リポジトリに入れてある。
データセットを作るときにはモデルを呼ばない。

ポリシーに書く数字はすべて、下の `POLICY_VALUES` か、disputes.py の異議の種類から取る。
アプリにとってはポリシーが正: 承認ワークフロー（ステップ7）は同じ数字を使わなければならず、
テストで両者を比べる。

原稿の書式（ポリシー1本につき1ファイル）は上の例のとおり:
タイトル、最初の空行までの「名前: 値」の行、見出し、1行で1段落の本文、箇条書き、
そして表の名前だけの行（その表に置き換わる）。
"""

from pathlib import Path

import pandas as pd

from datagen.disputes import CATEGORIES, REASON_CODES
from datagen.render import Block, as_pdf, as_text

MANUSCRIPTS = Path(__file__).parent / "policies"

# The numbers of the policies. Amounts are in rupees. These are our assumptions: the brief asks
# for "a refund above a threshold" and "a second approver for high-impact actions" without numbers.
# ポリシーの数字。金額はルピー。これは自分たちの仮定: 課題文は「しきい値を超える返金」
# 「影響の大きい操作には2人目の承認者」と言うだけで、数字は示していない。
POLICY_VALUES = {
    # Refunds: up to the first limit an analyst decides alone; up to the second, one approver;
    # above it, two approvers, one of them level 2.
    # 返金: 1つ目の上限まではアナリストが単独で決める。2つ目の上限までは承認者1人。
    # それを超えると承認者2人（うち1人はレベル2）。
    "refund_no_approval_max": 5_000,
    "refund_one_approver_max": 50_000,
    # Payout holds always need approval; above this amount or this many days, a second approver.
    # 支払い保留は必ず承認が要る。この金額かこの日数を超えると、2人目の承認者が要る。
    "payout_hold_one_approver_max": 500_000,
    "payout_hold_one_approver_days": 7,
    "payout_hold_max_days": 30,
    # A representment above this disputed amount is approved before it is sent to the network.
    # 異議の金額がこれを超える反論は、ネットワークに送る前に承認を受ける。
    "representment_approval_min": 50_000,
    # Disputes this close to their deadline are escalated.
    # 期限までの残りがこの時間以内の異議は、エスカレーションする。
    "dispute_escalation_hours": 48,
    # Merchant monitoring: the refund rate of the last days against the earlier baseline.
    # 加盟店の監視: 直近の数日の返金率を、それ以前の基準と比べる。
    "refund_rate_window_days": 7,
    "refund_rate_ratio": 2.0,
    "refund_rate_min_refunds": 20,
    "chargeback_rate_review_percent": 1.0,
    # Card testing: this many declined payments from one device, subnet or card range in the window.
    # カードテスト: この時間内に、1つの端末・サブネット・カードの範囲から、この件数の拒否。
    "card_testing_declines": 20,
    "card_testing_window_minutes": 30,
    # Refund abuse: this many refunds to one customer at one merchant within the period.
    # 返金の悪用: この期間内に、1人の顧客が1つの加盟店から受けた返金がこの件数。
    "refund_abuse_refunds": 4,
    "refund_abuse_days": 30,
    # Fraud rings: the links that join customers, and how many customers make a ring. The numbers
    # are those of the code (src/riskcopilot/correlation/rings.py); a test keeps the two equal.
    # 不正グループ: 顧客を結ぶつながりと、何人でグループとするか。数字は、コード
    # （src/riskcopilot/correlation/rings.py）のものと同じ。テストで、2つが等しいことを保つ。
    "ring_min_customers": 5,
    "ring_shared_device_customers": 4,
    "ring_shared_device_days": 7,
    "ring_mule_senders": 10,
    "ring_mule_days": 7,
    "ring_contact_family_customers": 5,
    "ring_device_family_devices": 3,
    # Alert bands of the risk score (0 to 1). The review threshold is the one in the model file
    # (src/riskcopilot/scoring/fraud_model.json); a test keeps the two equal.
    # リスクスコア（0〜1）のアラートの区分。見直しのしきい値は、モデルのファイル
    # （src/riskcopilot/scoring/fraud_model.json）にあるものと同じ。テストで、2つが等しいことを保つ。
    "score_review": 0.15,
    "score_high": 0.90,
    # Retention, in days or years. Logs are kept for one year: the DPDP Rules 2025 ask for logs and
    # the personal data they concern to be retained for at least a year (rules 6 and 8).
    # 保存期間（日または年）。ログは1年残す。DPDP Rules 2025 が、ログとそれに関わる個人データを
    # 最低1年保持するよう求めているため（Rule 6 と Rule 8）。
    "log_retention_days": 365,
    "audit_retention_years": 7,
    "transaction_retention_years": 10,
    "complaint_retention_years": 3,
    # Unmasking: how long a revealed value stays visible, and how many reveals a day trigger a review.
    # マスク解除: 表示した値が見えている時間と、1日に何回の解除で見直しの対象になるか。
    "unmask_visible_minutes": 5,
    "unmask_daily_review_count": 20,
}
# Tables a manuscript can ask for by putting {name} alone on a line.
# 原稿が {名前} だけの行で呼び出せる表。
TABLES = {
    "evidence_table": (
        ["Dispute category", "Required evidence", "Days to respond"],
        [
            [category, ", ".join(spec["evidence"]).replace("_", " "), str(spec["days"])]
            for category, spec in CATEGORIES.items()
        ],
    ),
    "reason_code_table": (
        ["Network", "Reason code", "Dispute category", "Network description"],
        [list(code) for code in REASON_CODES],
    ),
}


def _values() -> dict[str, str]:
    """The policy values as text for the manuscripts: amounts as "Rs. 5,000", other numbers as they are.

    ポリシーの数字を、原稿に入れる文字列にする: 金額は "Rs. 5,000"、それ以外の数字はそのまま。
    """
    money = {
        "refund_no_approval_max",
        "refund_one_approver_max",
        "payout_hold_one_approver_max",
        "representment_approval_min",
    }
    return {
        name: f"Rs. {value:,}" if name in money else f"{value:g}" for name, value in POLICY_VALUES.items()
    }


def parse_manuscript(text: str) -> tuple[dict[str, str], list[Block]]:
    """Read one manuscript: its header fields and its content as blocks for `datagen.render`.

    In: the text of a manuscript file. Out: ({"Title": ..., "Policy ID": ..., ...}, blocks).
    Placeholders are filled from `POLICY_VALUES`; an unknown placeholder raises an error, so a
    policy can never state a number that the code does not know.

    原稿を1本読む: ヘッダーの項目と、`datagen.render` 用のブロックにした中身。

    入力: 原稿ファイルの文章。出力:（{"Title": ..., "Policy ID": ..., ...}、ブロック）。
    置き換える箇所は `POLICY_VALUES` から埋める。知らない名前があればエラーにするので、
    コードが知らない数字をポリシーが書くことはない。
    """
    head, _, body = text.partition("\n\n")
    lines = head.strip().split("\n")
    meta = {"Title": lines[0].removeprefix("# ").strip()}
    meta.update(dict(line.split(": ", 1) for line in lines[1:]))
    blocks: list[Block] = [
        ("title", meta["Title"]),
        ("fields", [(name, value) for name, value in meta.items() if name != "Title"]),
    ]
    values = _values()
    for raw in body.split("\n"):
        line = raw.strip()
        if not line:
            continue
        if line.startswith("{") and line.endswith("}") and line[1:-1] in TABLES:
            blocks.append(("table", *TABLES[line[1:-1]]))
        elif line.startswith("## "):
            blocks.append(("heading", line[3:]))
        elif line.startswith("- "):
            item = line[2:].format_map(values)
            if blocks[-1][0] == "list":
                blocks[-1][1].append(item)
            else:
                blocks.append(("list", [item]))
        else:
            blocks.append(("para", line.format_map(values)))
    return meta, blocks


def make_policies() -> list[dict]:
    """Read every manuscript and render it: one dict per policy with its header, text and PDF.

    Out: dicts with policy_id, title, version, effective_from, owner, file_name, `text` (the words
    a reader sees) and `content` (the PDF), sorted by policy ID.

    原稿をすべて読んで描画する。ポリシー1本につき辞書1つ（ヘッダー、文章、PDF）。

    出力: policy_id、title、version、effective_from、owner、file_name、`text`（読む人に見える言葉）、
    `content`（PDF）を持つ辞書。ポリシー ID の順。
    """
    policies = []
    for path in sorted(MANUSCRIPTS.glob("POL-*.md")):
        meta, blocks = parse_manuscript(path.read_text(encoding="utf-8"))
        policies.append(
            {
                "policy_id": meta["Policy ID"],
                "title": meta["Title"],
                "version": meta["Version"],
                "effective_from": meta["Effective from"],
                "owner": meta["Owner"],
                "file_name": f"{path.stem}.pdf",
                "text": as_text(blocks),
                "content": as_pdf(blocks, meta["Title"]),
            }
        )
    return policies


def write_policies(policies: list[dict], folder: Path) -> None:
    """Write the policy PDFs and `register.csv`, the list of policies with version and owner.

    ポリシーの PDF と `register.csv`（版と担当部署つきのポリシーの一覧）を書く。
    """
    folder.mkdir(parents=True, exist_ok=True)
    for stale in folder.glob("POL-*.pdf"):
        stale.unlink()
    for policy in policies:
        (folder / policy["file_name"]).write_bytes(policy["content"])
    columns = ["policy_id", "title", "version", "effective_from", "owner", "file_name"]
    pd.DataFrame(policies)[columns].to_csv(folder / "register.csv", index=False)
