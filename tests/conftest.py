"""Fixtures shared by the dataset tests.

データセットのテストが共通で使う準備（fixture）。
"""

import json

import pandas as pd
import pytest

from datagen.build import generate, write
from datagen.config import GenConfig
from datagen.paysim import synthetic_base


@pytest.fixture(scope="session")
def out(tmp_path_factory):
    """Generate the small dataset once for the whole test run and return its folder.

    It uses the stand-ins for PaySim and Loghub, so no downloaded file is needed.

    小さいデータセットをテスト全体で1回だけ生成し、そのフォルダを返す。

    PaySim と Loghub は代用データを使うので、ダウンロードしたファイルは要らない。
    """
    cfg = GenConfig.small()
    folder = tmp_path_factory.mktemp("generated")
    write(generate(cfg, synthetic_base(cfg.n_transactions * 2, cfg.seed)), cfg, folder, "synthetic-base")
    return folder


@pytest.fixture(scope="session")
def batch(out):
    """The batch CSV as a frame of strings (empty cells stay empty strings).

    バッチの CSV を、文字列の表として読む（空のセルは空文字のまま）。
    """
    return pd.read_csv(out / "transactions.csv", dtype=str, keep_default_na=False)


@pytest.fixture(scope="session")
def stream(out):
    """The stream file as a list of JSON events.

    ストリームのファイルを、JSON イベントのリストとして読む。
    """
    return [json.loads(line) for line in (out / "transactions_stream.jsonl").read_text().splitlines()]


@pytest.fixture(scope="session")
def labels(out):
    """The ground-truth labels as a frame of strings.

    正解ラベルを、文字列の表として読む。
    """
    return pd.read_csv(out / "labels" / "transactions_labels.csv", dtype=str, keep_default_na=False)
