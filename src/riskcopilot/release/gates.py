"""The numbers a release must reach in the quality gate.

The gate runs in CI on the small dataset that is generated without any download, with the model,
rules and thresholds exactly as they would ship. The same measures on the full dataset are in
docs/evidence; they are better than on the small one, whose base transactions are a stand-in.

    recall      share of the labelled fraud that raised an alert; the brief asks for 0.80
    precision   share of the alerts that are fraud; a floor against regressions, set below what
                the shipped model reaches on the small dataset (0.45), not a target of the brief
    rings       planted rings found, of five; the brief asks for three; none may be invented
    evidence    share of the disputes whose evidence is judged complete or incomplete as labelled
    citations   share of the claims in drafted letters whose facts are in the sources they cite
    sale day    share of good customers' purchases on a sale day (the same price twice within the
                hour) that raise an alert; the shipped rules raise none. Added after the
                bad-release drill: a rule change passed every gate above and alerted on every
                second purchase of such a day, which the labelled dataset does not contain

リリースが、品質ゲートで達していなければならない数字。

ゲートは CI で、ダウンロードなしで生成できる小さいデータセットに対して動く。モデル・ルール・しきい値は、
出荷するものそのまま。全量のデータセットでの同じ指標は docs/evidence にある。小さいデータセットは、
もとの取引が代用データなので、全量より低い数字になる。

    recall      ラベルが不正の取引のうち、アラートが出た割合。課題文は 0.80 を求めている
    precision   アラートのうち、不正だった割合。品質の後退を止めるための下限で、出荷するモデルが
                小さいデータセットで出す値（0.45）より下に置いた。課題文の目標ではない
    rings       仕込んだ 5 つの不正グループのうち、見つけた数。課題文は 3 つを求めている。作り話は 0
    evidence    証拠の過不足の判定が、ラベルと合った異議の割合
    citations   下書きの主張のうち、挙げた出典に事実があるものの割合
    sale day    セール日の正常な顧客の購入（同じ値段を1時間のうちに2回）のうち、アラートになる割合。
                出荷するルールでは 0。悪いリリースの訓練のあとで足した: あるルールの変更が、上のゲートを
                すべて通りながら、そういう日の2回めの購入をすべてアラートにした。ラベルつきの
                データセットには、そういう日が入っていない
"""

RECALL_MIN = 0.80
PRECISION_MIN = 0.40
RINGS_FOUND_MIN = 3
FALSE_RINGS_MAX = 0
EVIDENCE_AGREEMENT_MIN = 0.90
CITATION_FAITHFULNESS_MIN = 1.0
SALE_DAY_ALERTS_MAX = 0.05
