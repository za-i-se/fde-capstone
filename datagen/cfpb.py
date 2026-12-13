"""Take the credit card and money transfer complaints, with their narratives, out of the CFPB archive.

    make fetch-cfpb       # download five monthly files of the official archive (about 90 MB)
    make cfpb-sample      # run this script: write data/raw/cfpb/complaints_sample.csv (about 15 MB)

Where the narratives are. The CFPB stopped publishing complaint narratives in August 2026: the
Consumer Complaint Database (bulk file and API) now holds only the classification of each complaint.
The narratives that had been published are kept by the CFPB itself as monthly zip files in its
"Consumer Complaint Database Narratives Archive":
https://www.consumerfinance.gov/foia-requests/foia-electronic-reading-room/cfpb-consumer-complaint-database-narratives-archive/

This script reads those zip files without unpacking them and keeps the complaints of the two
product groups the brief names that have a narrative of a usable length. Company names, states and
ZIP codes are not copied. The narratives were de-identified by the CFPB: personal details appear
as XXXX, and the generator later puts synthetic values in their place.

This module uses the standard library only, so it can run on its own.

CFPB のアーカイブから、クレジットカードと送金の苦情を本文つきで取り出す。

本文のありか。CFPB は 2026 年8月に苦情の本文の公開をやめた。苦情データベース（一括ファイルと
API）に今あるのは、各苦情の分類だけ。それまでに公開されていた本文は、CFPB 自身が
「Consumer Complaint Database Narratives Archive」に月ごとの zip として残している（上の URL）。

このスクリプトは、その zip を展開せずに読み、課題文が挙げる2つの製品グループの苦情のうち、
使える長さの本文があるものを残す。会社名、州、郵便番号は写さない。
本文は CFPB が匿名化している。個人に関する部分は XXXX になっていて、あとで生成器が
そこに合成の値を入れる。

このモジュールは標準ライブラリだけを使うので、単独で実行できる。
"""

import argparse
import csv
import io
import zipfile
from pathlib import Path

# CFPB has renamed its product categories over the years; these are the names of the two groups.
# CFPB は製品の分類名を何度か変えている。以下は2つのグループに当たる名前。
GROUPS = {
    "credit_card": {"Credit card", "Credit card or prepaid card"},
    "money_transfer": {"Money transfer, virtual currency, or money service", "Money transfers"},
}
SAMPLE_COLUMNS = [
    "complaint_id",
    "group",
    "date_received",
    "product",
    "sub_product",
    "issue",
    "sub_issue",
    "narrative",
]
# Narratives shorter than this say too little to be a complaint email; longer ones are cut by the generator.
# これより短い本文は、苦情のメールにするには内容が少なすぎる。長い本文は生成器が切り詰める。
MIN_NARRATIVE_CHARS = 200


def extract_complaints(archive_folder: Path) -> list[dict]:
    """Read every zip in `archive_folder` and keep the complaints of the two groups that have a narrative.

    Out: the kept rows as dicts with SAMPLE_COLUMNS, sorted by complaint ID (so the result does not
    depend on the order in which the files are read). A complaint that appears in two files is kept once.

    `archive_folder` の zip をすべて読み、2つのグループの苦情のうち本文があるものを残す。

    出力: 残した行（SAMPLE_COLUMNS を持つ辞書）。苦情 ID の順に並べるので、結果はファイルを読む順に
    左右されない。2つのファイルに出てくる苦情は1回だけ残す。
    """
    group_of = {product: group for group, products in GROUPS.items() for product in products}
    kept: dict[str, dict] = {}
    csv.field_size_limit(10**8)
    for zip_path in sorted(archive_folder.glob("*.zip")):
        with zipfile.ZipFile(zip_path) as archive, archive.open(archive.infolist()[0]) as raw:
            for row in csv.DictReader(io.TextIOWrapper(raw, encoding="utf-8-sig", newline="")):
                group = group_of.get(row["Product"])
                narrative = " ".join(row.get("Consumer complaint narrative", "").split())
                if group is None or len(narrative) < MIN_NARRATIVE_CHARS:
                    continue
                kept[row["Complaint ID"]] = {
                    "complaint_id": row["Complaint ID"],
                    "group": group,
                    "date_received": row["Date received"],
                    "product": row["Product"],
                    "sub_product": row["Sub-product"],
                    "issue": row["Issue"],
                    "sub_issue": row["Sub-issue"],
                    "narrative": narrative,
                }
    return sorted(kept.values(), key=lambda row: int(row["complaint_id"]))


def main() -> None:
    """Command-line entry point: read the archive folder, write the sample CSV, print what was kept.

    コマンドラインの入口: アーカイブのフォルダを読み、標本の CSV を書き、残した件数を表示する。
    """
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument(
        "--archive", type=Path, default=Path("data/raw/cfpb/archive"), help="folder with the zips"
    )
    parser.add_argument("--out", type=Path, default=Path("data/raw/cfpb/complaints_sample.csv"))
    args = parser.parse_args()

    rows = extract_complaints(args.archive)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    with open(args.out, "w", encoding="utf-8", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=SAMPLE_COLUMNS)
        writer.writeheader()
        writer.writerows(rows)
    by_group = {group: sum(row["group"] == group for row in rows) for group in GROUPS}
    print(f"kept {len(rows)} complaints with a narrative {by_group} in {args.out}")


if __name__ == "__main__":
    main()
