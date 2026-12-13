"""Turn a document (a list of blocks) into a PDF, into a "scanned" image, and into plain text.

A document is described once, as a list of blocks, and can then be written in three ways:

    ("title", "Order confirmation")
    ("heading", "Items")
    ("para", "One paragraph of text.")
    ("fields", [("Order number", "ORD-12345"), ("Amount", "Rs. 1,200.00")])
    ("table", ["Date", "Amount"], [["01 Nov 2026", "120.00"], ...])
    ("list", ["first point", "second point"])

`as_text` gives the words a reader sees. It is the ground truth for text extraction and OCR, and
what the search for canary values runs over. The PDF and the image show the same words; only the
layout differs (the PDF puts a field's name and value in two cells, without the colon).

The output is deterministic: reportlab runs in its "invariant" mode (no creation time, no random
document ID), and the noise of a scanned image comes from the random generator that is passed in.

文書（ブロックのリスト）を、PDF、「スキャンした」画像、プレーンテキストにする。

文書は、上の例のようなブロックのリストとして1回だけ書き、それを3通りに書き出せる。

`as_text` は、読む人に見える言葉を返す。テキスト抽出と OCR の正解になり、機密値の検索もこれに
対して行う。PDF と画像には同じ言葉が出る。違うのはレイアウトだけ
（PDF では、項目の名前と値が2つのセルに分かれ、コロンは付かない）。

出力は毎回同じになる: reportlab は "invariant" モード（作成時刻なし、ランダムな文書 ID なし）で
動かし、スキャン画像のノイズは、渡された乱数生成器から作る。
"""

import io
import textwrap
from xml.sax.saxutils import escape

import numpy as np
from PIL import Image, ImageDraw, ImageFilter, ImageFont
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.platypus import ListFlowable, ListItem, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

Block = tuple
# An A4 page at about 130 dots per inch, the resolution of a quick phone or office scan.
# A4 の1ページを約 130 dpi で表した大きさ。スマホや事務所の簡単なスキャンの解像度。
SCAN_SIZE = (1075, 1520)
SCAN_MARGIN = 70
SCAN_FONT_SIZE = 19
SCAN_CHARS_PER_LINE = 92


def as_text(blocks: list[Block]) -> str:
    """The words of a document as plain text, one block after another.

    Fields become "Name: value" lines and table rows are joined with " | ".
    Example: [("title", "Receipt"), ("fields", [("Amount", "Rs. 5")])] -> "Receipt\\nAmount: Rs. 5".

    文書の言葉をプレーンテキストにする（ブロックを順に並べる）。

    fields は "名前: 値" の行になり、表の行は " | " でつなぐ。
    例: [("title", "Receipt"), ("fields", [("Amount", "Rs. 5")])] → "Receipt\\nAmount: Rs. 5"。
    """
    lines: list[str] = []
    for kind, *content in blocks:
        if kind in ("title", "heading", "para"):
            lines.append(content[0])
        elif kind == "fields":
            lines += [f"{name}: {value}" for name, value in content[0]]
        elif kind == "table":
            lines += [" | ".join(row) for row in [content[0], *content[1]]]
        elif kind == "list":
            lines += [f"- {item}" for item in content[0]]
        else:
            raise ValueError(f"unknown block kind: {kind}")
    return "\n".join(lines)


def as_pdf(blocks: list[Block], title: str) -> bytes:
    """Render a document as a PDF with selectable text (A4, one column).

    In: the blocks and the title stored in the PDF's properties. Out: the bytes of the PDF file.
    The same blocks always give the same bytes.

    文書を、文字を選択できる PDF にする（A4、1段組）。

    入力: ブロックと、PDF のプロパティに入れるタイトル。出力: PDF ファイルのバイト列。
    同じブロックからは、必ず同じバイト列ができる。
    """
    styles = getSampleStyleSheet()
    body = styles["BodyText"]
    grid = TableStyle(
        [
            ("GRID", (0, 0), (-1, -1), 0.4, colors.grey),
            ("FONTSIZE", (0, 0), (-1, -1), 8),
            ("VALIGN", (0, 0), (-1, -1), "TOP"),
        ]
    )
    story = []
    for kind, *content in blocks:
        if kind == "title":
            story.append(Paragraph(escape(content[0]), styles["Title"]))
        elif kind == "heading":
            story.append(Paragraph(escape(content[0]), styles["Heading2"]))
        elif kind == "para":
            story.append(Paragraph(escape(content[0]), body))
        elif kind == "fields":
            rows = [[Paragraph(escape(n), body), Paragraph(escape(v), body)] for n, v in content[0]]
            story.append(Table(rows, colWidths=[55 * mm, 110 * mm], style=grid))
        elif kind == "table":
            rows = [
                [Paragraph(escape(cell), styles["Normal"]) for cell in row]
                for row in [content[0], *content[1]]
            ]
            header = TableStyle([("BACKGROUND", (0, 0), (-1, 0), colors.lightgrey)])
            table = Table(rows, repeatRows=1, style=grid)
            table.setStyle(header)
            story.append(table)
        elif kind == "list":
            items = [ListItem(Paragraph(escape(item), body)) for item in content[0]]
            story.append(ListFlowable(items, bulletType="bullet", leftIndent=14))
        else:
            raise ValueError(f"unknown block kind: {kind}")
        story.append(Spacer(1, 3 * mm))
    buffer = io.BytesIO()
    margins = {"leftMargin": 20 * mm, "rightMargin": 20 * mm, "topMargin": 18 * mm, "bottomMargin": 18 * mm}
    SimpleDocTemplate(buffer, pagesize=A4, invariant=1, title=title, **margins).build(story)
    return buffer.getvalue()


def as_scan(blocks: list[Block], rng: np.random.Generator) -> tuple[bytes, float]:
    """Render a document as a JPEG that looks like a scan: slightly turned, blurred and noisy.

    The text is drawn in one font, line by line, then the page is rotated by 0.6 to 2.4 degrees in
    either direction, blurred a little and covered with grey noise. Text that does not fit on one
    page is cut off, as it would be on a one-page scan.
    In: the blocks and a random generator. Out: (the bytes of the JPEG, the rotation in degrees).

    文書を、スキャンしたように見える JPEG にする: 少し傾き、ぼやけ、ノイズがのっている。

    文字は1種類のフォントで1行ずつ描き、そのあとページを左右どちらかに 0.6〜2.4 度回し、
    少しぼかし、灰色のノイズをのせる。1ページに入りきらない文字は切れる（1ページのスキャンと同じ）。
    入力: ブロックと乱数生成器。出力:（JPEG のバイト列、回した角度）。
    """
    font = ImageFont.load_default(size=SCAN_FONT_SIZE)
    page = Image.new("L", SCAN_SIZE, 255)
    draw = ImageDraw.Draw(page)
    y = SCAN_MARGIN
    for line in as_text(blocks).split("\n"):
        for part in textwrap.wrap(line, SCAN_CHARS_PER_LINE) or [""]:
            if y > SCAN_SIZE[1] - SCAN_MARGIN:
                break
            draw.text((SCAN_MARGIN, y), part, font=font, fill=25)
            y += SCAN_FONT_SIZE + 9
    angle = float(rng.uniform(0.6, 2.4) * rng.choice([-1, 1]))
    page = page.rotate(angle, resample=Image.Resampling.BICUBIC, fillcolor=255)
    page = page.filter(ImageFilter.GaussianBlur(0.6))
    noise = rng.normal(0, 9, (SCAN_SIZE[1], SCAN_SIZE[0]))
    noisy = np.clip(np.asarray(page, dtype=np.float64) - 8 + noise, 0, 255).astype(np.uint8)
    buffer = io.BytesIO()
    Image.fromarray(noisy, mode="L").save(buffer, "JPEG", quality=72)
    return buffer.getvalue(), round(angle, 2)
