"""The model: a logistic regression kept as a readable JSON file.

A logistic regression gives each feature one weight. The score of a transaction is

    probability = 1 / (1 + exp(-(intercept + sum of contributions)))
    contribution of a feature = weight * (value - mean) / scale

so every feature's share of the score is a number that can be read off, and the largest positive
shares are the reasons for the score. The file holds the feature names, their means and scales
(from the training data), the weights, the intercept, the two alert thresholds and where the
model came from. Nothing in it is executable, and a change to it shows up as a diff.

Computing a score needs only the standard library. scikit-learn is used to train (train.py) and
is not installed where the worker runs.

モデル: ロジスティック回帰を、読める JSON ファイルとして持つ。

ロジスティック回帰は、特徴量ごとに重みを1つ持つ。取引のスコアは上の式のとおり:
確率 = 1 / (1 + exp(-(切片 + 寄与の合計)))、特徴量の寄与 = 重み ×（値 − 平均）÷ ばらつき。

だから、どの特徴量がスコアのどれだけを占めるかが、数字として読み取れる。正の寄与の大きいものが、
そのスコアの理由になる。ファイルには、特徴量の名前、その平均とばらつき（訓練データのもの）、重み、
切片、アラートのしきい値2つ、モデルの出どころが入っている。実行できるものは何も入っておらず、
変更は差分として見える。

スコアの計算に要るのは、標準ライブラリだけ。scikit-learn は訓練（train.py）で使い、
ワーカーが動く場所には入れない。
"""

import json
import math
from dataclasses import dataclass
from pathlib import Path

MODEL_FILE = Path(__file__).parent / "fraud_model.json"


@dataclass(frozen=True)
class LinearModel:
    """A logistic regression loaded from its JSON file.

    JSON ファイルから読み込んだロジスティック回帰。
    """

    version: str
    features: tuple[str, ...]
    means: tuple[float, ...]
    scales: tuple[float, ...]
    weights: tuple[float, ...]
    intercept: float
    review_threshold: float
    high_threshold: float

    @classmethod
    def load(cls, path: Path = MODEL_FILE) -> "LinearModel":
        """Read a model file and check that it is complete and consistent.

        Raises ValueError for lists of different lengths, a scale that is not positive, or
        thresholds that are not in order.

        モデルのファイルを読み、欠けや食い違いがないことを確かめる。

        リストの長さが違う、ばらつきが正でない、しきい値の順番がおかしい、のどれかなら
        ValueError を出す。
        """
        data = json.loads(path.read_text(encoding="utf-8"))
        names = tuple(data["features"])
        columns = [tuple(float(x) for x in data[key]) for key in ("means", "scales", "weights")]
        if not names or any(len(column) != len(names) for column in columns):
            raise ValueError("the model file lists features, means, scales and weights of different lengths")
        if any(scale <= 0 for scale in columns[1]):
            raise ValueError("every scale in the model file must be positive")
        review, high = float(data["thresholds"]["review"]), float(data["thresholds"]["high"])
        if not 0 < review <= high <= 1:
            raise ValueError("the thresholds must satisfy 0 < review <= high <= 1")
        return cls(str(data["version"]), names, *columns, float(data["intercept"]), review, high)

    def explain(self, features: dict[str, float]) -> tuple[float, dict[str, float]]:
        """The probability of fraud for these features, and each feature's contribution to it.

        Out: (probability between 0 and 1, {feature name: contribution}). The contributions and
        the intercept add up to the log-odds of the probability.

        この特徴量に対する不正の確率と、特徴量ごとの寄与。

        出力:（0〜1 の確率、{特徴量の名前: 寄与}）。寄与と切片を足すと、確率の対数オッズになる。
        """
        contributions = {
            name: weight * (features[name] - mean) / scale
            for name, mean, scale, weight in zip(
                self.features, self.means, self.scales, self.weights, strict=True
            )
        }
        log_odds = self.intercept + sum(contributions.values())
        return 1.0 / (1.0 + math.exp(-max(min(log_odds, 60.0), -60.0))), contributions
