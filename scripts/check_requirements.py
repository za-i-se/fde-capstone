#!/usr/bin/env python3
"""Check docs/requirements.md against the assignment brief.

What it proves:
  1. Every quote in the "Requirement (verbatim)" column really appears in the brief.
  2. Every piece of the brief's text is claimed by at least one requirement row
     (or is listed in BOILERPLATE below: headings, table headers, page numbers).
  3. IDs are unique and Tier / Target / Status use the allowed vocabulary.
  4. The Japanese translation (docs/requirements.ja.md) has the same IDs in the same
     order, with the same Tier / Target / Status / Evidence.

Matching ignores whitespace and the bullet character, so PDF line wraps do not matter.
Rows whose ID prefix is in NON_BRIEF_PREFIXES come from the instructor's verbal
briefing, not from the PDF, and are skipped for checks 1 and 2.

Usage:  python3 scripts/check_requirements.py            (exit code 1 on any failure)
        python3 scripts/check_requirements.py --sync-ja  (copy Tier / Target / Status /
                                                          Evidence from the English file
                                                          into the Japanese one, then check)
The brief text was produced with:  pdftotext docs/brief/brief.pdf docs/brief/brief.txt
"""

from __future__ import annotations

import re
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
BRIEF = ROOT / "docs" / "brief" / "brief.txt"
REQS = ROOT / "docs" / "requirements.md"
REQS_JA = ROOT / "docs" / "requirements.ja.md"

FRAGMENT_SEP = "‖"
NON_BRIEF_PREFIXES = {"PNL", "ADV", "SUB"}

TIERS = {"P0", "P1", "P2", "P3", "S", "D", "DOC", "RUB", "CTX"}
TARGETS = {"Built", "Partial", "Stubbed", "Designed only", "Document", "Presentation", "—"}
STATUSES = {
    "Not started",
    "In progress",
    "Built",
    "Partial",
    "Stubbed",
    "Designed only",
    "Done",
    "Blocked",
    "—",
}

# Lines of the brief that are not requirements: titles, section headings,
# table column headers, row numbers and page markers. Matched as whole lines only.
BOILERPLATE = {
    "AI-Powered Payment Fraud and Dispute Operations",
    "Copilot",
    "Digital Payments Domain (Fraud, Chargebacks and Merchant Risk)",
    "Overview",
    "Sample queries your system should handle:",
    "Requirement 1 (Basic)",
    "Requirement 2 (Advanced)",
    "Data Protection and Access Control",
    "Data Class",
    "Examples",
    "Required Treatment",
    "Security Engineering and Release Readiness",
    "Seeded vulnerability remediation",
    "CI/CD with release-blocking gates",
    "Gate",
    "Minimum Checks",
    "Privileged actions with human approval",
    "Operational Resilience",
    "Failure simulations",
    "Failure",
    "Expected Behaviour",
    "Operational incident and recovery drill",
    "Load testing and scalability",
    "Observability",  # section heading; the NFR row label is quoted via its own fragment
    "Non-Functional Requirements",
    "NFR Dimension",
    "Target / Requirement",
    "Dataset",
    "Source",
    "Format",
    "Target Volume",
    "How to Get It",
    "Public Datasets (download links)",
    "#",
    "What It Contains",
    "Link",
    "1",
    "2",
    "3",
    "Key Fields (minimum required schema)",
    "Transactions",
    "Disputes",
    "Privileged Actions (audit)",
    "Field Name",
    "Type",
    "Description",
    "Assignment Scope and Expectations (1 Week, Individual)",
    "Must be built and working (thin end-to-end slice)",
    "Must be demonstrated with evidence (small scale is acceptable)",
    "Covered in the design only",
    "Documentation and Evidence",
    "Deployment (Optional)",
    "Evaluation Rubric",
    "Criterion",
    "Weight",
    "Excellent (5)",
    "Adequate (3)",
    "Weak (1)",
}
PAGE_MARKER = re.compile(r"^Page \d+$")
ROW = re.compile(r"^\|\s*([A-Z]+)-(\d+)\s*\|")


def squash(text: str) -> str:
    """Remove whitespace and bullets so line wraps in the PDF do not matter."""
    return re.sub(r"[\s•\x0c]", "", text)


def load_brief() -> tuple[str, list[str]]:
    """Return the squashed brief text and, per squashed char, nothing else needed."""
    kept: list[str] = []
    # A heading that is also a table label (e.g. "Transactions") appears several times.
    # Only whole-line matches are dropped, and each BOILERPLATE entry may drop any number
    # of lines; labels that are requirements are longer strings and are quoted in rows.
    for line in BRIEF.read_text(encoding="utf-8").replace("\x0c", "\n").splitlines():
        s = line.strip()
        if not s or PAGE_MARKER.match(s) or s in BOILERPLATE:
            continue
        kept.append(s)
    readable = "\n".join(kept)
    return readable, kept


def split_cells(line: str) -> list[str]:
    return [c.strip() for c in re.split(r"(?<!\\)\|", line.strip().strip("|"))]


def sync_ja(rows: list[dict]) -> None:
    """Copy the last four cells of every row from the English file into the Japanese file."""
    by_id = {r["id"]: r for r in rows}
    out = []
    for line in REQS_JA.read_text(encoding="utf-8").splitlines():
        m = ROW.match(line)
        if m and m.group(1) != "A":
            cells = split_cells(line)
            r = by_id.get(cells[0])
            if r and len(cells) == 7:
                cells[3:] = [r["tier"], r["target"], r["status"], r["evidence"]]
                line = "| " + " | ".join(cells) + " |"
        out.append(line)
    REQS_JA.write_text("\n".join(out) + "\n", encoding="utf-8")


def parse_rows(path: Path = REQS) -> list[dict]:
    rows = []
    for n, line in enumerate(path.read_text(encoding="utf-8").splitlines(), 1):
        m = ROW.match(line)
        if not m or m.group(1) == "A":  # A-nn rows are assumptions, a different table
            continue
        cells = [c.strip() for c in re.split(r"(?<!\\)\|", line.strip().strip("|"))]
        cells = [c.replace("\\|", "|") for c in cells]
        if len(cells) != 7:
            sys.exit(f"{path.name}:{n}: expected 7 columns, got {len(cells)}: {line[:80]}")
        rid, verbatim, ja, tier, target, status, evidence = cells
        rows.append(
            dict(
                line=n,
                id=rid,
                prefix=rid.split("-")[0],
                verbatim=verbatim,
                ja=ja,
                tier=tier,
                target=target,
                status=status,
                evidence=evidence,
            )
        )
    return rows


def main() -> int:
    readable, _ = load_brief()
    # Map each squashed char back to its position in the readable text.
    idx = [i for i, ch in enumerate(readable) if not re.match(r"[\s•]", ch)]
    flat = "".join(readable[i] for i in idx)
    covered = [False] * len(flat)

    rows = parse_rows()
    problems: list[str] = []

    if "--sync-ja" in sys.argv:
        sync_ja(rows)
    ja_rows = parse_rows(REQS_JA)
    if [r["id"] for r in ja_rows] != [r["id"] for r in rows]:
        en_ids, ja_ids = [r["id"] for r in rows], [r["id"] for r in ja_rows]
        diff = sorted(set(en_ids) ^ set(ja_ids)) or "same IDs, different order"
        problems.append(f"requirements.ja.md: IDs differ from requirements.md: {diff}")
    else:
        for r, j in zip(rows, ja_rows, strict=True):
            for key in ("tier", "target", "status", "evidence"):
                if r[key] != j[key]:
                    where = f"requirements.ja.md {r['id']} (line {j['line']})"
                    problems.append(f"{where}: {key} '{j[key]}' differs from English '{r[key]}'")
            if not j["verbatim"]:
                problems.append(f"requirements.ja.md {r['id']} (line {j['line']}): empty translation")

    for rid, count in Counter(r["id"] for r in rows).items():
        if count > 1:
            problems.append(f"duplicate ID {rid} ({count} rows)")
    for r in rows:
        for key, allowed in (("tier", TIERS), ("target", TARGETS), ("status", STATUSES)):
            if r[key] not in allowed:
                where = f"{r['id']} (line {r['line']})"
                problems.append(f"{where}: {key} '{r[key]}' is not one of {sorted(allowed)}")
        if not r["ja"]:
            problems.append(f"{r['id']} (line {r['line']}): empty Japanese gloss")

    fragments = []
    for r in rows:
        if r["prefix"] in NON_BRIEF_PREFIXES:
            continue
        for frag in r["verbatim"].split(FRAGMENT_SEP):
            if squash(frag):
                fragments.append((squash(frag), frag.strip(), r))

    # Longest first, so short labels ("string") cannot steal part of a longer quote.
    shared = 0
    for flat_frag, frag, r in sorted(fragments, key=lambda f: -len(f[0])):
        starts = [m.start() for m in re.finditer(re.escape(flat_frag), flat)]
        if not starts:
            problems.append(f'{r["id"]} (line {r["line"]}): quote not found in brief: "{frag[:90]}"')
            continue
        span = len(flat_frag)
        fresh = [s for s in starts if not any(covered[s : s + span])]
        partly = [s for s in starts if not all(covered[s : s + span])]
        start = (fresh or partly or starts)[0]
        if not fresh and not partly:
            shared += 1  # a second row quoting the same text (a compound bullet split into rows)
        for i in range(start, start + span):
            covered[i] = True

    # Uncovered text, reported in readable form.
    gaps = []
    i = 0
    while i < len(flat):
        if covered[i]:
            i += 1
            continue
        j = i
        while j < len(flat) and not covered[j]:
            j += 1
        gaps.append(readable[idx[i] : idx[j - 1] + 1].replace("\n", " "))
        i = j

    brief_rows = [r for r in rows if r["prefix"] not in NON_BRIEF_PREFIXES]
    total, done = len(flat), sum(covered)
    verbal = len(rows) - len(brief_rows)
    origin = f"from the brief: {len(brief_rows)}, from the verbal briefing: {verbal}"
    print(f"Requirement rows: {len(rows)}  ({origin})")
    print(f"Quotes checked against the brief: {len(fragments)}  (quotes shared by several rows: {shared})")
    share = f"{done}/{total} characters ({done / total:.1%})"
    print(f"Brief text claimed by a row: {share}, whitespace and headings excluded")
    print(f"Unclaimed pieces of the brief: {len(gaps)}")
    for g in gaps:
        print(f'  UNCLAIMED: "{g}"')
    print(f"Japanese translation rows in step with the English file: {len(ja_rows)}/{len(rows)}")
    for name in ("tier", "target", "status"):
        counts = Counter(r[name] for r in rows)
        print(f"By {name}: " + ", ".join(f"{k}={v}" for k, v in sorted(counts.items())))
    for p in problems:
        print(f"  PROBLEM: {p}")

    ok = not problems and not gaps
    print("RESULT: PASS" if ok else "RESULT: FAIL")
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
