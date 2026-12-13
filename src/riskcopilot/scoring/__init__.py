"""Fraud scoring: features from the history, rules, a small model, one score with reason codes.

Nothing in this package imports ingestion, a language model or an LLM client. A score is computed
from tokens and numbers only, in well under a millisecond, with the standard library.

不正の採点: 履歴から作る特徴量、ルール、小さなモデル、理由コードつきの1つのスコア。

このパッケージは、取り込み・言語モデル・LLM のクライアントを一切 import しない。スコアは、
トークンと数字だけから、標準ライブラリだけで、1 ミリ秒よりずっと短い時間で計算する。
"""
