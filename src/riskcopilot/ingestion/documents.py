"""Get the text out of document files: PDFs and scanned images.

PDF. A PDF stores where each word is drawn, not what it means. A form such as an order
confirmation is a table of labels and values, and plain text extraction returns "Customer Vedant
Doctor": the label and the value run together and nothing says that a name follows. This module
finds the tables of a page, takes their cells apart, and writes a two-column table as
"label: value" lines and a wider one as "cell | cell" lines. Text outside tables is kept in
reading order, with the lines of one paragraph joined again. The protection rules that recognise
a name after a label depend on this.

Images. A scanned page holds no text at all. It is read with Tesseract (OCR). OCR makes mistakes,
above all in long identifiers, so OCR text is protected more strictly than other text (see the
`strict` option of the text protector). If Tesseract is not installed, the image is not read and
`image_text` returns None: the document is then registered without any content.

文書のファイルから文章を取り出す: PDF とスキャン画像。

PDF。PDF が持っているのは、どの言葉をどこに描くかであって、その意味ではない。注文確認のような
書類は、ラベルと値の表でできている。ふつうに文字を取り出すと "Customer Vedant Doctor" となり、
ラベルと値がつながってしまって、「このあとが氏名だ」という手がかりが消える。このモジュールは、
ページの表を見つけてセルに分け、2列の表は「ラベル: 値」の行に、それより広い表は「セル | セル」の
行にする。表の外の文章は読む順に並べ、同じ段落の行はつなぎ直す。ラベルのあとの氏名を見分ける
保護の規則は、これに頼っている。

画像。スキャンしたページには、文字のデータがまったくない。Tesseract（OCR）で読む。OCR は
間違える。特に長い識別子で間違えるので、OCR の文章は、ほかの文章より厳しく保護する
（文章を保護する部品の `strict` を参照）。Tesseract が入っていなければ、画像は読まず、
`image_text` は None を返す。その文書は、中身なしで登録される。
"""

import logging
import shutil
from pathlib import Path

import pdfplumber
import pytesseract
from PIL import Image

# How a list bullet arrives after extraction, depending on the font of the PDF.
# 箇条書きの記号が、取り出したあとにどう見えるか。PDF のフォントによって変わる。
BULLETS = ("•", "\x7f", "(cid:127)", "")
# Lines closer together than this (in points) belong to one paragraph.
# 行どうしの間隔がこれ（ポイント）より狭ければ、同じ段落とみなす。
SAME_PARAGRAPH_GAP = 3

# pdfminer, which pdfplumber uses, logs details of every object it reads.
# pdfplumber が使う pdfminer は、読んだものの詳細をいちいちログに書く。
logging.getLogger("pdfminer").setLevel(logging.ERROR)


def pdf_text(path: Path) -> str:
    """The text of a PDF, with tables turned into "label: value" and "cell | cell" lines.

    Example: a two-column table row ("Customer", "Vedant Doctor") becomes "Customer: Vedant Doctor".

    PDF の文章を返す。表は「ラベル: 値」と「セル | セル」の行にする。

    例: 2列の表の行（"Customer"、"Vedant Doctor"）は、"Customer: Vedant Doctor" になる。
    """
    lines: list[str] = []
    with pdfplumber.open(path) as pdf:
        for page in pdf.pages:
            tables = page.find_tables()
            # Each piece: (top, bottom, text, is_table), so that tables and text can be put in order.
            # 部品ごとに（上端、下端、文章、表かどうか）を持つ。表と文章を、読む順に並べるため。
            pieces = [(t.bbox[1], t.bbox[3], _table_text(t.extract()), True) for t in tables]
            for line in page.extract_text_lines():
                middle = (line["top"] + line["bottom"]) / 2
                if not any(t.bbox[1] <= middle <= t.bbox[3] for t in tables):
                    pieces.append((line["top"], line["bottom"], line["text"].strip(), False))
            lines += _join_paragraphs(sorted(pieces, key=lambda piece: piece[0]))
    return "\n".join(lines)


def _table_text(rows: list[list[str | None]]) -> str:
    """The rows of one table as lines: "label: value" for two columns, "a | b | c" for more.

    表1つの行を、文章の行にする: 2列なら「ラベル: 値」、それより多ければ "a | b | c"。
    """
    lines = []
    for row in rows:
        cells = [" ".join((cell or "").split()) for cell in row]
        lines.append(f"{cells[0]}: {cells[1]}" if len(cells) == 2 else " | ".join(cells))
    return "\n".join(lines)


def _join_paragraphs(pieces: list[tuple[float, float, str, bool]]) -> list[str]:
    """Join the wrapped lines of a paragraph into one line, and write a list bullet as "- ".

    段落の折り返された行を1行につなぎ、箇条書きの記号を "- " にする。
    """
    joined: list[tuple[float, str, bool]] = []
    for top, bottom, text, is_table in pieces:
        bullet = next((b for b in BULLETS if text.startswith(b)), None)
        if bullet:
            text = "- " + text[len(bullet) :].strip()
        continues = joined and not is_table and not joined[-1][2] and not bullet
        if continues and top - joined[-1][0] < SAME_PARAGRAPH_GAP:
            joined[-1] = (bottom, f"{joined[-1][1]} {text}", False)
        else:
            joined.append((bottom, text, is_table))
    return [text for _, text, _ in joined]


def ocr_available() -> bool:
    """Whether the Tesseract program is installed on this machine.

    このマシンに Tesseract のプログラムが入っているかどうか。
    """
    return shutil.which("tesseract") is not None


def image_text(path: Path) -> str | None:
    """The text Tesseract reads from an image, or None when Tesseract is not installed.

    Tesseract が画像から読み取った文章。Tesseract が入っていなければ None。
    """
    if not ocr_available():
        return None
    with Image.open(path) as image:
        return pytesseract.image_to_string(image).strip()
