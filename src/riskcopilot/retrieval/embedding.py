"""Embeddings: turning a passage into a vector, with a small model that runs on this machine.

The model is BAAI/bge-small-en-v1.5 (384 numbers per text, MIT licence), run through fastembed
and ONNX Runtime. No API key is needed and no text leaves the machine. The model file (66 MB) is
downloaded once into a local folder and read from there afterwards, without any network call.

This is the only module that imports fastembed.

embedding: 文章の一節を、ベクトルにする。このマシンの上で動く、小さなモデルを使う。

モデルは BAAI/bge-small-en-v1.5（文章1つにつき 384 個の数、MIT ライセンス）。fastembed と
ONNX Runtime で動かす。API キーは要らず、文章はマシンの外に出ない。モデルのファイル（66 MB）は、
一度だけ手元のフォルダにダウンロードし、そのあとは、通信せずにそこから読む。

fastembed を import するのは、このモジュールだけ。
"""

import os
from collections.abc import Sequence
from pathlib import Path
from typing import Protocol

DEFAULT_MODEL = "BAAI/bge-small-en-v1.5"
DEFAULT_SIZE = 384
# Texts given to the model at once. Small batches of similar length were the fastest when measured.
# モデルに一度に渡す文章の数。長さの近いものを少しずつ渡すのが、測ったなかでいちばん速かった。
BATCH_SIZE = 16


class Embedder(Protocol):
    """Anything that turns texts into vectors of a fixed size. `name` identifies the model.

    文章を、決まった長さのベクトルにするもの。`name` は、モデルを見分けるための名前。
    """

    name: str
    size: int

    def embed(self, texts: Sequence[str]) -> list[list[float]]:
        """One vector per text, in the same order. / 文章1つにつきベクトル1つ。順番は同じ。"""
        ...


class FastEmbedder:
    """The local embedding model. It is loaded on first use, because loading takes about a second.

    手元で動く embedding のモデル。読み込みに1秒ほどかかるので、最初に使うときに読み込む。
    """

    def __init__(self, cache_dir: Path, name: str = DEFAULT_MODEL, size: int = DEFAULT_SIZE) -> None:
        """Remember where the model file is kept. Nothing is loaded or downloaded yet.

        モデルのファイルの置き場所を覚える。まだ何も読み込まず、ダウンロードもしない。
        """
        self.name = name
        self.size = size
        self._cache_dir = cache_dir
        self._model = None

    def _load(self):
        """Load the model from the local folder; download it first if it is not there yet.

        手元のフォルダからモデルを読み込む。まだなければ、先にダウンロードする。
        """
        if self._model is None:
            os.environ.setdefault("HF_HUB_DISABLE_TELEMETRY", "1")
            from fastembed import TextEmbedding

            self._cache_dir.mkdir(parents=True, exist_ok=True)
            options = {"model_name": self.name, "cache_dir": str(self._cache_dir)}
            try:
                self._model = TextEmbedding(**options, local_files_only=True)
            except Exception:
                self._model = TextEmbedding(**options)
        return self._model

    def embed(self, texts: Sequence[str]) -> list[list[float]]:
        """One vector of 384 numbers per text. A question and a passage are embedded the same way.

        文章1つにつき、384 個の数のベクトル1つ。質問も、文書の一節も、同じやり方でベクトルにする。
        """
        return [vector.tolist() for vector in self._load().embed(list(texts), batch_size=BATCH_SIZE)]
