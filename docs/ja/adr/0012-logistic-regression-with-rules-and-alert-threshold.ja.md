# ADR 0012: risk score = ルール + JSON で持つ logistic regression。しきい値は、合意した alert の予算から決める

[English](../../adr/0012-logistic-regression-with-rules-and-alert-threshold.md)

- 状態: Accepted（2026-12-13）
- 要件: FRD-01、FRD-02、SCH-08、SCH-09、EVAL-02、NFR-02、NFR-07、NFR-19、MB-02

## 背景

すべての取引に、理由コード（reason code）つきの score が要ります。score はリアルタイムに計算し、LLM には決して依存させません。課題文は、「合意した alert の予算で」recall が 80% 以上であることを求めていますが、予算の数字は示していません。データには、6 種類の不正が入っています: 元になった PaySim の不正と、仕込んだ 5 つの不正グループです。そのうち 1 つ（card testing）は、最後の 30 分にだけ起きます。

## 検討した選択肢

**モデル**

1. **Logistic regression。** score は、特徴量ごとの項の合計です。だから、ある score に対する各特徴量の取り分が正確に分かり、それを理由として見せられます。モデルは、数十個の数字です。
2. **Gradient boosting。** ふつうは、こちらのほうが正確です。ただし、理由には近似（SHAP）が要ります。モデルはバイナリのファイルになり、scoring が動く場所に scikit-learn を入れる必要があります。

**ルール**: 既知のパターンに対する明示的なルールを、持つか持たないか。

**特徴量の履歴**: worker のメモリに持つか、イベントごと・特徴量ごとにデータベースへ問い合わせるか。

## 決定

- **既知のパターンにはルール、残りには logistic regression。score は、2 つのうち大きいほう。** ルールは 4 つです。
  - 10 分以内に、同じ金額がもう一度
  - 1 つの端末かサブネットから、30 分に 20 回の拒否（ポリシー POL-014）
  - 7 日間に 8 人以上の顧客が支払った、新しい受け取り口座への送金
  - 7 日間に 4 人以上の顧客が使った、1 つの端末

  ルールが発火すると、score は少なくとも 0.95 になります。
- **モデルは JSON ファイル**です（`scoring/fraud_model.json`）: 特徴量の名前、平均、尺度、重み、切片、しきい値、そして出どころ。scoring は、標準ライブラリだけを使います。scikit-learn は訓練のときだけの依存で、アプリのイメージには入っていません。
- **理由コード**: 発火したルール。次に、プラスの取り分が大きいモデルの特徴量を 3 つまで。ただし、その取引に実際にあるものだけです（値が平均より上で、重みがプラス）。score には、必ず 1 つ以上のコードが付きます。空のリストは、データベースが断ります。
- **特徴量は、その時点のものです。** `FeatureState` は、ある取引を、それより前の履歴から説明し、そのあとでその取引を履歴に足します。訓練は、保存された取引を同じクラスに通します。評価は、本番のコードで採点します。だから、報告した数字は、worker が実際に出す数字です。テストと、全データでの検査が、これを確かめています（保存された score から数えると、報告の件数とちょうど一致する）。
- **履歴は worker のメモリにあり**、起動のときにデータベースから作り直します。
- **時間で 80/20 に分けます。** 最初の 48,000 件で訓練し、最後の 12,000 件でテストします。正解ラベルは、訓練のスクリプトだけが生成器のファイルから読みます。データベースには決して入れません。
- **前提 A-01: アナリストのチームは、1 日に 400 件の alert を見られる**（2026-12-13 に合意。このデータセットでは、不正 1 件あたり alert が約 1.3 件）。review のしきい値は、訓練の部分で 1 日 400 件の alert になる score で、**0.15** です。サービスは、しきい値で alert を出します。alert の件数に上限はかけません。ポリシー POL-013 にも同じ数字があり、テストが 2 つを一致させています。
- **モデルは、「顧客のあいだで共有されている」特徴量と、集中（burst）の特徴量を使いません。** これらは、ルールと correlation（ステップ 5）が使います。トレードオフを参照してください。

## テストの部分で測った結果（12,000 件の取引、不正 2,098 件。訓練には使っていない）

| | Alert | Recall | Precision |
|---|---|---|---|
| **ルール + logistic regression、しきい値 0.15** | 2,725 | **0.916**（2,098 件中 1,921 件） | **0.705** |
| Logistic regression だけ、alert の数は同じ | 2,725 | 0.771 | 0.594 |
| ルールだけ | 1,280 | 0.610 | 0.999 |
| ルール + gradient boosting、alert の数は同じ | 2,725 | 0.931 | 0.717 |

| 不正の種類（テストの部分） | 不正 | Alert が出た数 |
|---|---|---|
| PaySim の元データ | 1,626 | 1,471（0.905） |
| R2 card testing | 340 | 319（0.938） |
| R4 加盟店の共謀 | 131 | 131（1.000） |

| 訓練の部分でしきい値を決めた予算 | テストでの recall | テストでの precision |
|---|---|---|
| 1 日 200 件 | 0.764 | 0.956 |
| 1 日 300 件 | 0.870 | 0.860 |
| 1 日 400 件（合意した数） | 0.918 | 0.698 |
| 1 日 500 件 | 0.939 | 0.625 |

score を 1 つ計算する時間は、ノート PC で、データベースを除いて 0.02 ms（P50）、0.034 ms（P99）です。報告の全体は [docs/evidence/scoring-evaluation.json](../../evidence/scoring-evaluation.json) にあります。

## トレードオフ

- **Gradient boosting は、同じ alert の数で 1.5 ポイント多く捕まえます**（0.931 対 0.916）。それより、正確な理由と、読めるモデルを選びました。
- **少しずつ長く続く不正グループ（R5）は、scoring では捕まりません**（全期間で 150 件中 0 件）。この取引は、1 件ずつ見るとふつうに見えます。これは、ステップ 5 の correlation が狙うものです。
- **Card testing は、ルールだけが捕まえます。** 訓練の期間には、この攻撃がありません。だから、モデルだけでは、ほとんど見つけられません。ルールがあるのは、このためです。
- **最初の評価では、共有の特徴量をモデルに入れていました。そのときは、テストの部分にある正当な共有利用の取引 173 件のうち、48 件に alert が出ました**（家族の端末、職場のネットワーク）。そこで、訓練の部分の中に検証用の分割を作り、特徴量の組を選び直しました（その種の取引に alert が出る割合は、特徴量ありで 27%、なしで 11%。recall の差は 0.6 ポイント）。そのうえでテストの部分を測り直すと、173 件中 16 件でした。テストの部分を 2 回見たことを、ここに書いておきます。
- **Alert の件数は、このデータセットのものです。** 不正が取引の 15% を占めるのは、課題文が、PaySim から抜き出すときに不正の行をすべて残すよう求めているためです。しきい値での alert は、訓練の部分で 1 日 393 件、テストの日々で 447 件です。テストの日々には、card testing の集中が入っています（いちばん多い日で 712 件）。そういう日を扱えるようにするのが、alert をケースにまとめる処理（ステップ 5）です。
- **仕込んだパターンは、きれいです。** また、PaySim の不正の対の 2 件目は、1 つのルール（同じ金額がもう一度）で見つかります。本物のデータなら、数字は下がります。
- **Worker は 1 つです。** 特徴量の履歴はメモリにあるので、worker を複数にするなら、共有の置き場所が要ります。拒否された支払いは、起動のときにゲートウェイのログから読み込みます。

## コードの場所

- [src/riskcopilot/scoring/features.py](../../../src/riskcopilot/scoring/features.py): `FeatureState`: その時点の特徴量（`features` のあとに `observe`）
- [src/riskcopilot/scoring/rules.py](../../../src/riskcopilot/scoring/rules.py): 4 つのルールと、そのしきい値
- [src/riskcopilot/scoring/model.py](../../../src/riskcopilot/scoring/model.py): `LinearModel`: JSON ファイルを読み込み、score と、特徴量ごとの正確な取り分を返す
- [src/riskcopilot/scoring/fraud_model.json](../../../src/riskcopilot/scoring/fraud_model.json): 訓練したモデルと、review のしきい値
- [src/riskcopilot/scoring/scorer.py](../../../src/riskcopilot/scoring/scorer.py): `Scorer.score`: score、band、理由コード
- [src/riskcopilot/scoring/history.py](../../../src/riskcopilot/scoring/history.py): 起動のときの履歴の作り直し。score と alert の保存
- [src/riskcopilot/worker.py](../../../src/riskcopilot/worker.py): `run`: 新しい取引を、保存するのと同じ savepoint の中で採点する
- [src/riskcopilot/db/migrations/0005_scores_and_alerts.sql](../../../src/riskcopilot/db/migrations/0005_scores_and_alerts.sql): score と alert。理由の空のリストは断る
- [training/fraud_model.py](../../../training/fraud_model.py): 訓練、時間での分割、しきい値、評価
- [docs/evidence/scoring-evaluation.json](../../evidence/scoring-evaluation.json): 評価の報告
- [tests/scoring/test_scoring.py](../../../tests/scoring/test_scoring.py): 特徴量、ルール、理由コード、LLM のコードを読み込まないこと
- [tests/scoring/test_worker_scoring.py](../../../tests/scoring/test_worker_scoring.py): 再起動しても、読み直しても、同じ score になる
- [tests/training/test_fraud_model.py](../../../tests/training/test_fraud_model.py): 分割、しきい値、すべての不正に対する recall
