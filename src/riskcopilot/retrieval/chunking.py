"""Cutting stored documents into chunks, the units that search works on.

    policy      one chunk per section; the header (ID, version, owner) is not searched
    complaint   one chunk, or several cut at paragraph ends when the text is long
    evidence    one chunk per document; an image that could not be read gives none
    case_note   one chunk per investigation note, restricted to the roles that may read notes

A chunk carries what a search needs to filter on (kind, dispute, merchant, audience) and an ID
that an answer can cite: "<document ID>#<position>", for example "policy:POL-007#2".

Pure functions: a document goes in, chunks come out. Nothing here touches a database or a model.

保存した文書を、検索の単位であるチャンクに切る。

    policy      節ごとに1つ。ヘッダー（ID、版、担当部署）は、検索の対象にしない
    complaint   1つ。長い文章は、段落の切れ目でいくつかに切る
    evidence    文書ごとに1つ。読めなかった画像からは、何も作らない
    case_note   調査メモごとに1つ。メモを読んでよい役割だけに限る

チャンクは、検索が絞り込みに使うもの（種類、異議、加盟店、見てよい範囲）と、答えが出典にできる ID を持つ:
「文書の ID#位置」。例: "policy:POL-007#2"。

純粋な関数: 文書を入れると、チャンクが出てくる。データベースにもモデルにも触らない。
"""

import hashlib
import re
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import date

from riskcopilot.protection.tokens import Kind

# The embedding model reads at most 512 word pieces; 1,200 characters of English stay below that.
# embedding のモデルが読めるのは 512 語片まで。英語の 1,200 文字なら、それに収まる。
MAX_CHARS = 1200
# A policy starts with its title and five header lines (ID, version, effective date, owner, scope).
# ポリシーは、題名と、ヘッダーの5行（ID、版、発効日、担当部署、対象）で始まる。
POLICY_HEADER_LINES = 6
POLICY_HEADER = "About this policy"
# Changing how chunks are cut changes this number, so that every chunk is indexed again.
# 切り方を変えたら、この数字を変える。すべてのチャンクが索引し直される。
CHUNKER_VERSION = "1"

STAFF = "staff"
CASE_WORK = "case_work"
RESTRICTED = "restricted"
AUDIENCE_OF = {"policy": STAFF, "complaint": CASE_WORK, "evidence": CASE_WORK, "case_note": RESTRICTED}

_TOKEN = re.compile(r"\b(" + "|".join(kind.value for kind in Kind) + r")_[a-z2-7]{16}\b")
_HEX_AS_LETTERS = str.maketrans("0123456789abcdef", "ghijklmnopqrstuv")
_LIST_ITEM = re.compile(r"^(\d+[.)]|[-•*])\s")
# Where a long text may be cut, from the best place to the worst, and how the parts are joined again.
# 長い文章を切ってよい場所（良い順）と、切ったものをつなぎ直すときの文字。
_CUTS = ((r"\n\s*\n", "\n\n"), (r"\n", "\n"), (r"(?<=[.!?])\s+", " "), (r"\s+", " "))


@dataclass(frozen=True)
class Chunk:
    """One unit of search: a passage of protected text and what is known about where it is from.

    検索の単位1つ: 保護した文章の一節と、それがどこから来たかについて分かっていること。
    """

    chunk_id: str
    doc_id: str
    position: int
    kind: str
    title: str
    section: str
    text: str
    dispute_id: str | None
    merchant_id: str | None
    declared_type: str | None
    audience: str
    # What a search can be filtered by, beside the merchant and the dispute. They are labels of
    # the chunk and not part of what is indexed, so they are not in the fingerprint below.
    # 加盟店と dispute のほかに、検索を絞り込めるもの。チャンクに付ける metadata であって、
    # 索引に入れる中身ではないので、下の指紋には含めない。
    reason_code: str | None = None
    payment_method: str | None = None
    document_date: date | None = None

    @property
    def content_hash(self) -> str:
        """A fingerprint of everything that is indexed. The same chunk always gives the same value.

        It is a SHA-256 hash written with the letters g to v instead of hexadecimal digits. A
        hash in the usual notation holds runs of digits, and now and then such a run looks like a
        card number to a scan of the index. Written in letters, it cannot.

        索引に入れるものすべての指紋。同じチャンクからは、いつも同じ値が出る。

        SHA-256 のハッシュを、16 進数の数字ではなく、g から v の文字で書いたもの。ふつうの書き方の
        ハッシュには数字の並びが入り、索引を走査したときに、まれにカード番号のように見える。
        文字で書けば、そうならない。
        """
        parts = (
            CHUNKER_VERSION, self.kind, self.title, self.section, self.text, self.dispute_id or "",
            self.merchant_id or "", self.declared_type or "", self.audience,
        )  # fmt: skip
        digest = hashlib.sha256("\x1f".join(parts).encode()).hexdigest()
        return digest.translate(_HEX_AS_LETTERS)


def for_embedding(title: str, section: str, text: str) -> str:
    """The text that the embedding model reads for a chunk: title, section and passage.

    A token such as "EML_qgxcfr3mud4i3mgx" is replaced by the word for its kind, "[email]". The
    model cannot read a token, and this way the vector says "an email address is mentioned" and
    nothing about which one.
    Example: ("Refund", "", "Reply to EML_qgxcfr3mud4i3mgx") -> "Refund\\nReply to [email]".

    embedding のモデルがチャンクについて読む文章: 題名、節の名前、本文。

    "EML_qgxcfr3mud4i3mgx" のようなトークンは、その種類を表す語 "[email]" に置き換える。モデルは
    トークンを読めない。こうしておけば、ベクトルは「メールアドレスが出てくる」ことだけを表し、
    どのアドレスかは表さない。
    """
    words = {kind.value: f"[{kind.name.lower().replace('_', ' ')}]" for kind in Kind}
    joined = "\n".join(part for part in (title, section, text) if part)
    return _TOKEN.sub(lambda match: words[match.group(1)], joined)


def split_text(text: str, limit: int = MAX_CHARS) -> list[str]:
    """Cut a text into pieces of at most `limit` characters, at the best place available.

    Paragraph ends are preferred, then line ends, then sentence ends, then spaces. A text that
    fits is returned whole. Example: two paragraphs of 800 characters -> two pieces.

    文章を、`limit` 文字以内のかたまりに切る。切る場所は、できるだけ良いところを選ぶ。

    段落の終わりを優先し、次に行の終わり、文の終わり、空白の順。収まる文章は、そのまま返す。
    例: 800 文字の段落が2つ → 2つのかたまり。
    """
    text = text.strip()
    if len(text) <= limit:
        return [text] if text else []
    for pattern, joiner in _CUTS:
        parts = [part for part in re.split(pattern, text) if part.strip()]
        if len(parts) < 2:
            continue
        pieces, current = [], ""
        for part in parts:
            candidate = f"{current}{joiner}{part}" if current else part
            if len(candidate) <= limit:
                current = candidate
            else:
                pieces += [current] if current else []
                current = part
        return [piece for packed in [*pieces, current] for piece in split_text(packed, limit)]
    return [text[start : start + limit] for start in range(0, len(text), limit)]


def _is_heading(line: str) -> bool:
    """Whether a line of a policy is a section heading: short, no sentence end, not a table row or list item.

    ポリシーの1行が、節の見出しかどうか: 短く、文の終わりがなく、表の行でも箇条書きでもない。
    """
    return (
        len(line) <= 70
        and not line.endswith((".", ":", ";", ","))
        and ": " not in line
        and " | " not in line
        and not _LIST_ITEM.match(line)
    )


def policy_sections(body: str) -> list[tuple[str, str]]:
    """The sections of a policy as (heading, text). The header lines come first, as "About this policy".

    Example: "Card Data Handling\\nPolicy ID: POL-007\\n...\\nCard numbers\\nA full card number ..."
    -> [("About this policy", "Policy ID: POL-007\\n..."), ("Card numbers", "A full card number ...")].

    ポリシーの節を（見出し、本文）で返す。最初は、ヘッダーの行を "About this policy" としたもの。
    """
    lines = [line.strip() for line in body.split("\n") if line.strip()]
    sections = [(POLICY_HEADER, lines[1:POLICY_HEADER_LINES])]
    for line in lines[POLICY_HEADER_LINES:]:
        if _is_heading(line):
            sections.append((line, []))
        else:
            sections[-1][1].append(line)
    return [(heading, "\n".join(text)) for heading, text in sections if text]


def chunks_of(document: Mapping) -> list[Chunk]:
    """Cut one stored document into its chunks.

    In: a row of the `documents` table (doc_id, kind, subject, body, dispute_id, merchant_id,
    declared_type, extraction), with, when they are known, the reason code and payment method
    of its dispute and the day it was received (reason_code, payment_method, document_date).
    Out: its chunks in order; none for a document without text.

    保存した文書1件を、チャンクに切る。

    入力: `documents` の表の1行。分かっていれば、その dispute の reason code と支払い方法、受け取った日
    （reason_code、payment_method、document_date）も付ける。
    出力: 順番に並んだチャンク。文章のない文書からは、何も出ない。
    """
    kind, body = document["kind"], document["body"] or ""
    if document.get("extraction") == "unreadable" or not body.strip():
        return []
    if kind == "policy":
        title = document["subject"] or ""
        passages = [(heading, piece) for heading, text in policy_sections(body) for piece in split_text(text)]
    elif kind == "evidence":
        title = (document["declared_type"] or "evidence").replace("_", " ")
        passages = [("", piece) for piece in split_text(body)]
    else:
        title = document["subject"] or ""
        passages = [("", piece) for piece in split_text(body)]
    return [
        Chunk(
            chunk_id=f"{document['doc_id']}#{position}",
            doc_id=document["doc_id"],
            position=position,
            kind=kind,
            title=title,
            section=section,
            text=text,
            dispute_id=document["dispute_id"],
            merchant_id=document["merchant_id"],
            declared_type=document["declared_type"],
            audience=AUDIENCE_OF[kind],
            reason_code=document.get("reason_code"),
            payment_method=document.get("payment_method"),
            document_date=document.get("document_date"),
        )
        for position, (section, text) in enumerate(passages)
        # The header of a policy (position 0) is not searched: it shares the title's words with
        # every section and would come back for any question about the policy without answering
        # it. Whoever needs the version or the owner reads it from the document itself.
        # ポリシーのヘッダー（位置 0）は、検索の対象にしない: 題名の語をすべての節と共有しているので、
        # そのポリシーについてのどんな質問にも、答えにならないまま返ってきてしまう。
        # 版や担当部署が要るときは、文書そのものから読む。
        if section != POLICY_HEADER
    ]
