"""The charts of the evidence pack are drawn from the measured numbers (scripts/evidence_charts.py).

証拠一式のグラフは、測った数字から描く（scripts/evidence_charts.py）。
"""

import json
from pathlib import Path
from xml.etree import ElementTree

from scripts import evidence_charts

SVG = "{http://www.w3.org/2000/svg}"
RESULT = json.loads(
    (Path(__file__).resolve().parent.parent / "docs" / "evidence" / "load-test.json").read_text()
)


def test_pairs_of_bars_carry_their_values_and_scale_within_each_pair():
    """Two bars for each group, the larger one full height, and every value written on the chart.

    組ごとに棒が2本。大きいほうが、いっぱいの高さになる。値は、すべてグラフに書かれる。
    """
    drawn = evidence_charts.bars("T", "N", [("P50", 900, 30), ("P99", 1800, 48)], ("before", "after"))
    tree = ElementTree.fromstring(drawn)  # noqa: S314 - the chart we have just drawn
    heights = [float(bar.get("height")) for bar in tree.iter(f"{SVG}rect") if bar.get("class") == "bar"]
    texts = [text.text for text in tree.iter(f"{SVG}text")]

    assert len(heights) == 4
    assert heights[0] == heights[2] and heights[1] < heights[0] / 20
    assert {"900", "30", "1,800", "48", "before", "after", "P50", "P99"} <= set(texts)


def test_line_has_a_point_for_every_second_and_names_the_highest():
    """One point for each value, and the peak written out.

    値ごとに点が1つ。いちばん高い値は、数字で書く。
    """
    drawn = evidence_charts.line("T", "N", [0, 5, 20, 12000, 300, 0], (1, 3), evidence_charts.WORDS["en"])
    tree = ElementTree.fromstring(drawn)  # noqa: S314 - the chart we have just drawn
    points = next(tree.iter(f"{SVG}polyline")).get("points").split()

    assert len(points) == 6
    assert any(text.text == "12,000 waiting" for text in tree.iter(f"{SVG}text"))


def test_charts_show_the_numbers_of_the_evidence_file_in_both_languages():
    """Four charts in each language, with the measured delays and failures on them, not typed-in ones.

    言語ごとに4つのグラフ。載っているのは、測った遅延と失敗の数で、手で打った数字ではない。
    """
    english, japanese = evidence_charts.charts(RESULT, "en"), evidence_charts.charts(RESULT, "ja")
    before = RESULT["steady_before_the_fix"]["delay"]["p99_ms"]
    failed = RESULT["copilot_with_people_at_once_before_the_fix"]["all requests"]["failed"]

    stems = {"chart-scoring-delay", "chart-burst-waiting", "chart-copilot-50-people"}
    stems.add("chart-copilot-300-people")
    assert set(english) == set(japanese) == stems
    held = RESULT["copilot_with_300_people_on_one_process"]["all requests"]["failed"]
    assert f">{held}<" in english["chart-copilot-300-people"]
    assert "ADR 0042" in english["chart-copilot-300-people"]
    assert "接続を返す" in japanese["chart-copilot-300-people"]
    for drawn in (*english.values(), *japanese.values()):
        ElementTree.fromstring(drawn)  # noqa: S314 - the chart we have just drawn
    assert (
        f">{before:,}<" in english["chart-scoring-delay"]
        and f">{before:,}<" in japanese["chart-scoring-delay"]
    )
    assert f">{failed}<" in english["chart-copilot-50-people"]
    assert "直す前" in japanese["chart-scoring-delay"] and "before" in english["chart-scoring-delay"]


def test_charts_are_written_as_files_for_both_languages(tmp_path, monkeypatch):
    """The command writes eight files: four charts, each in English and in Japanese.

    コマンドは、8つのファイルを書く: 4つのグラフを、英語と日本語で。
    """
    monkeypatch.setattr("sys.argv", ["evidence_charts", "--out", str(tmp_path)])

    assert evidence_charts.main() == 0
    assert sorted(path.name for path in tmp_path.iterdir()) == [
        "chart-burst-waiting.ja.svg",
        "chart-burst-waiting.svg",
        "chart-copilot-300-people.ja.svg",
        "chart-copilot-300-people.svg",
        "chart-copilot-50-people.ja.svg",
        "chart-copilot-50-people.svg",
        "chart-scoring-delay.ja.svg",
        "chart-scoring-delay.svg",
    ]
