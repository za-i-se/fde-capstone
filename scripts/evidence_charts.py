"""Draw the charts of the evidence pack from the measured results, as plain SVG files.

    uv run python -m scripts.evidence_charts

The numbers are read from docs/evidence/load-test.json; nothing is typed in by hand. Each chart
is written twice, with English and with Japanese labels, into docs/images/:

    chart-scoring-delay       the delay of a score before and after the worker's commit got a time limit
    chart-burst-waiting       events waiting, second by second, in the burst above one worker's limit
    chart-copilot-50-people   failed requests and the answer time with 8 and with 40 database connections
    chart-copilot-300-people  failed requests and the waits with the connection held or given back

SVG, because it shows as it is on GitHub, in a browser and in a slide, and needs no library.

証拠一式に載せるグラフを、測った結果から、素の SVG ファイルとして描く。

数字は docs/evidence/load-test.json から読む。手で打ち込むものはない。グラフはどれも、英語のラベルと
日本語のラベルの2通りを docs/images/ に書く（ファイルは上の3つ）。

SVG にしたのは、GitHub でも、ブラウザでも、スライドでも、そのまま表示でき、ライブラリが要らないから。
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from xml.sax.saxutils import escape

ROOT = Path(__file__).resolve().parent.parent
EVIDENCE = ROOT / "docs" / "evidence" / "load-test.json"
IMAGES = ROOT / "docs" / "images"

WIDTH, HEIGHT = 760, 380
LEFT, RIGHT, TOP, BOTTOM = 70, 30, 70, 60
BEFORE, AFTER, LINE, SHADE = "#DC2626", "#059669", "#4F46E5", "#FDE68A"
FONT = '-apple-system,"Segoe UI","Hiragino Sans","Yu Gothic","Noto Sans JP",Helvetica,Arial,sans-serif'

# The words on the charts, in the two languages. Technical terms stay as they are in the documents.
# グラフに出す言葉（2つの言語）。技術用語は、文書と同じ綴りのままにする。
WORDS = {
    "en": {
        "delay_title": "Delay of a score at 290 transactions a second (milliseconds)",
        "delay_note": "From the time an event was due to be sent until its score was committed",
        "before_wait": "before: commit after 500 messages",
        "after_wait": "after: commit after 20 ms at most",
        "burst_title": "Events waiting during a burst above one worker's limit",
        "burst_note": "{rate} a second for 30 seconds; {sent} events sent, {lost} lost, {twice} stored twice",
        "burst_phase": "burst",
        "seconds": "seconds",
        "peak": "{value} waiting",
        "copilot_title": "The copilot with 50 people at once",
        "copilot_note": "Two minutes; a stand-in model that waits as long as the real one",
        "failed": "requests failed",
        "answer": "answer, P50 (seconds)",
        "list": "queue of cases, P50 (seconds)",
        "before_pool": "before: 8 database connections",
        "after_pool": "after: 40 database connections",
        "many_title": "The copilot with 300 people at once, on one API process",
        "many_note": "Two minutes; 40 database connections; a stand-in model that waits like the real one",
        "answer_p95": "answer, P95 (seconds)",
        "list_p95": "queue of cases, P95 (seconds)",
        "before_lent": "before: the connection held while the model thinks",
        "after_lent": "after: the connection given back (ADR 0042)",
    },
    "ja": {
        "delay_title": "1 秒 290 件での score の遅延（ミリ秒）",
        "delay_note": "イベントを送る予定の時刻から、score が確定するまで",
        "before_wait": "直す前: 500 件たまったら確定",
        "after_wait": "直した後: 最長 20 ms で確定",
        "burst_title": "worker 1 つの限界を超える急増のあいだ、待っていたイベントの数",
        "burst_note": "1 秒 {rate} 件を 30 秒。送った {sent} 件のうち、失ったもの {lost}、二重の保存 {twice}",
        "burst_phase": "急増",
        "seconds": "秒",
        "peak": "{value} 件が待ち",
        "copilot_title": "同時 50 人での copilot",
        "copilot_note": "2 分間。モデルは、本物と同じだけ待つ代役",
        "failed": "失敗したリクエスト",
        "answer": "答え P50（秒）",
        "list": "case のキュー P50（秒）",
        "before_pool": "直す前: データベースの接続 8 本",
        "after_pool": "直した後: データベースの接続 40 本",
        "many_title": "同時 300 人での copilot（API のプロセス 1 つ）",
        "many_note": "2 分間。データベースの接続 40 本。モデルは、本物と同じだけ待つ代役",
        "answer_p95": "答え P95（秒）",
        "list_p95": "case のキュー P95（秒）",
        "before_lent": "直す前: モデルを待つあいだも接続を握る",
        "after_lent": "直した後: 接続を返す（ADR 0042）",
    },
}


def frame(title: str, note: str, body: list[str]) -> str:
    """Wrap chart elements in an SVG document with a title line and a note under it.

    グラフの要素を、タイトルの行とその下の注記を付けた SVG の文書にまとめる。
    """
    head = (
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {WIDTH} {HEIGHT}" width="{WIDTH}" '
        f'height="{HEIGHT}" role="img" aria-label="{escape(title)}">\n'
        f"<style>text{{font-family:{FONT};fill:#111827}}.title{{font-size:17px;font-weight:700}}"
        ".note{font-size:12px;fill:#374151}.label{font-size:12px}.value{font-size:12px;font-weight:600}"
        "</style>\n"
        f'<rect width="{WIDTH}" height="{HEIGHT}" fill="#FFFFFF"/>\n'
        f'<text x="24" y="32" class="title">{escape(title)}</text>\n'
        f'<text x="24" y="52" class="note">{escape(note)}</text>\n'
    )
    return head + "\n".join(body) + "\n</svg>\n"


def legend(entries: list[tuple[str, str]]) -> list[str]:
    """A row of coloured squares with their meanings, at the bottom of a chart.

    色の四角と、その意味を並べた行。グラフのいちばん下に置く。
    """
    parts, x = [], LEFT
    for colour, text in entries:
        parts.append(f'<rect x="{x}" y="{HEIGHT - 26}" width="12" height="12" fill="{colour}"/>')
        parts.append(f'<text x="{x + 18}" y="{HEIGHT - 16}" class="label">{escape(text)}</text>')
        x += 330
    return parts


def bars(title: str, note: str, groups: list[tuple[str, float, float]], names: tuple[str, str]) -> str:
    """Pairs of bars, before and after, each pair with its own scale and each bar with its value.

    In: a pair for each group as (label, value before, value after), and the two names for the
    legend. Each pair is scaled to its own larger value: the groups may have different units.

    直す前と後の棒の組を並べる。組ごとに縮尺を持ち、棒ごとに値を書く。

    入力: 組ごとの（ラベル、直す前の値、直した後の値）と、凡例に出す2つの名前。組は、それぞれの大きいほうの
    値に合わせて縮尺を決める: 組によって単位が違ってよい。
    """
    body = []
    room = (WIDTH - LEFT - RIGHT) / len(groups)
    floor, tallest = HEIGHT - BOTTOM, HEIGHT - BOTTOM - TOP - 20
    for number, (label, before, after) in enumerate(groups):
        centre = LEFT + room * number + room / 2
        scale = tallest / max(before, after, 1e-9)
        for colour, value, shift in ((BEFORE, before, -44), (AFTER, after, 4)):
            height = max(value * scale, 1.5)
            body.append(
                f'<rect class="bar" x="{centre + shift:.0f}" y="{floor - height:.1f}" width="40" '
                f'height="{height:.1f}" fill="{colour}"/>'
            )
            body.append(
                f'<text x="{centre + shift + 20:.0f}" y="{floor - height - 6:.1f}" class="value" '
                f'text-anchor="middle">{value:,.4g}</text>'
            )
        body.append(
            f'<text x="{centre:.0f}" y="{floor + 18}" class="label" text-anchor="middle">'
            f"{escape(label)}</text>"
        )
    body.append(f'<line x1="{LEFT}" y1="{floor}" x2="{WIDTH - RIGHT}" y2="{floor}" stroke="#6B7280"/>')
    return frame(title, note, body + legend([(BEFORE, names[0]), (AFTER, names[1])]))


def line(title: str, note: str, values: list[float], shaded: tuple[int, int], words: dict) -> str:
    """One value for each second as a line, with a phase shaded and the highest point named.

    1秒ごとの値を1本の線にする。ある区間に色を付け、いちばん高い点に名前を付ける。
    """
    floor, top = HEIGHT - BOTTOM, TOP + 20
    wide, high = WIDTH - LEFT - RIGHT, floor - top
    most = max(values) or 1
    step = wide / max(len(values) - 1, 1)
    points = " ".join(
        f"{LEFT + step * n:.1f},{floor - value / most * high:.1f}" for n, value in enumerate(values)
    )
    peak = values.index(max(values))
    body = [
        f'<rect x="{LEFT + step * shaded[0]:.1f}" y="{top}" width="{step * (shaded[1] - shaded[0]):.1f}" '
        f'height="{high}" fill="{SHADE}" opacity="0.6"/>',
        f'<text x="{LEFT + step * (shaded[0] + shaded[1]) / 2:.1f}" y="{top + 16}" class="label" '
        f'text-anchor="middle">{escape(words["burst_phase"])}</text>',
        f'<polyline class="series" fill="none" stroke="{LINE}" stroke-width="2" points="{points}"/>',
        f'<circle cx="{LEFT + step * peak:.1f}" cy="{top:.1f}" r="4" fill="{LINE}"/>',
        f'<text x="{LEFT + step * peak + 10:.1f}" y="{top + 4:.1f}" class="value">'
        f"{escape(words['peak'].format(value=f'{max(values):,.0f}'))}</text>",
        f'<line x1="{LEFT}" y1="{floor}" x2="{WIDTH - RIGHT}" y2="{floor}" stroke="#6B7280"/>',
    ]
    for second in range(0, len(values), 30):
        body.append(
            f'<text x="{LEFT + step * second:.1f}" y="{floor + 18}" class="label" text-anchor="middle">'
            f"{second}</text>"
        )
    body.append(
        f'<text x="{WIDTH - RIGHT}" y="{floor + 38}" class="label" text-anchor="end">'
        f"{escape(words['seconds'])}</text>"
    )
    return frame(title, note, body)


def charts(result: dict, language: str) -> dict[str, str]:
    """The four charts of the load test in one language. Out: file stem to SVG text.

    負荷テストの4つのグラフを、1つの言語で作る。出力: ファイル名（拡張子なし）から SVG の文への対応。
    """
    words = WORDS[language]
    before, after = result["steady_before_the_fix"]["delay"], result["steady"]["delay"]
    delay = bars(
        words["delay_title"],
        words["delay_note"],
        [(name.upper(), before[f"{name}_ms"], after[f"{name}_ms"]) for name in ("p50", "p95", "p99")],
        (words["before_wait"], words["after_wait"]),
    )
    burst = result["burst"]
    rate = max(phase["events_a_second"] for phase in burst["phases"])
    start = burst["phases"][0]["seconds"]
    note = words["burst_note"].format(
        rate=f"{rate:,.0f}", sent=f"{burst['sent']:,}", lost=burst["lost"], twice=burst["stored_twice"]
    )
    waiting = line(
        words["burst_title"],
        note,
        burst["each_second"]["waiting"],
        (start, start + burst["phases"][1]["seconds"]),
        words,
    )
    was, now = result["copilot_with_people_at_once_before_the_fix"], result["copilot_with_people_at_once"]
    copilot = bars(
        words["copilot_title"],
        words["copilot_note"],
        [
            (words["failed"], was["all requests"]["failed"], now["all requests"]["failed"]),
            (words["answer"], was["copilot answer"]["p50_ms"] / 1000, now["copilot answer"]["p50_ms"] / 1000),
            (words["list"], was["queue of cases"]["p50_ms"] / 1000, now["queue of cases"]["p50_ms"] / 1000),
        ],
        (words["before_pool"], words["after_pool"]),
    )
    held = result["copilot_with_300_people_on_one_process"]
    lent = result["copilot_with_300_people_on_one_process_after_giving_the_connection_back"]
    many = bars(
        words["many_title"],
        words["many_note"],
        [
            (words["failed"], held["all requests"]["failed"], lent["all requests"]["failed"]),
            (words["answer_p95"], *(run["copilot answer"]["p95_ms"] / 1000 for run in (held, lent))),
            (words["list_p95"], *(run["queue of cases"]["p95_ms"] / 1000 for run in (held, lent))),
        ],
        (words["before_lent"], words["after_lent"]),
    )
    return {
        "chart-scoring-delay": delay,
        "chart-burst-waiting": waiting,
        "chart-copilot-50-people": copilot,
        "chart-copilot-300-people": many,
    }


def main() -> int:
    """Read the load test's result and write every chart in both languages.

    負荷テストの結果を読み、すべてのグラフを両方の言語で書く。
    """
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--evidence", type=Path, default=EVIDENCE)
    parser.add_argument("--out", type=Path, default=IMAGES)
    arguments = parser.parse_args()
    result = json.loads(arguments.evidence.read_text())
    arguments.out.mkdir(parents=True, exist_ok=True)
    for language, suffix in (("en", ""), ("ja", ".ja")):
        for stem, drawn in charts(result, language).items():
            (arguments.out / f"{stem}{suffix}.svg").write_text(drawn, encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main())
