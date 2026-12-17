# ADR 0031: ケースは、結果を付けて、データベースが閉じる。人が判断したものは、計算し直さない

[English](../../adr/0031-a-case-is-closed-with-an-outcome-and-what-was-judged-stays.md)

- 状態: Accepted（2026-12-15）
- 要件: OBS-03（false positive の割合）、FBK-01（訓練に必要な判断）

## 背景

課題文は、リスクの指標の 1 つとして、false positive の割合を求めています。これまで、alert が正しかったかどうかを記録するものが、ありませんでした。ケースはすべて open のままで、ケースを閉じるコードもありませんでした。代わりに見せられる数字（alert が出た取引の割合、不正のチャージバックがある alert）は、false positive の割合ではありません。

## 検討した選択肢

- **Alert ごとに状態を持ち、1 件ずつ決める。** アナリストは、1 人の顧客の alert を、1 つのケースとして、まとめて扱います。12,000 件の alert を 1 件ずつ判断するのは、仕事のやり方と合いません。
- **ケースに結果を持たせ、閉じるときに付ける。** こちらを採用しました。
- **結果を、チャージバックから取る。** チャージバックは、数週間あとに届きます。顧客が異議を申し立てた不正についてしか、ありません。誤った alert については、何も分かりません。

## 決定

- **ケースは、`fraud` か `false_alarm` として閉じます。** ケースは、結果、閉じた時刻、閉じた人を持ちます（migration 0018）。制約が、この 3 つと状態をそろえます: ケースが閉じているのは、3 つすべてがあるとき、ちょうどそのときだけです。
- **閉じるのは、アプリではなく、データベースです。** アプリの役割には、状態や結果を変える権限がありません。アプリは、関数 `close_case` を呼びます。この関数は、ケースとその alert を閉じ、監査の行を書きます。すべて 1 つのトランザクションの中です。閉じられるのは、そのケースを割り当てられた人だけで、ケースが open のあいだだけです。
- **閉じたケースは、動きません。** Trigger が、誰が頼んでも、そのあとの変更と削除を、すべて断ります。例外は 1 つです: そのケースが属する ring。Correlation が、これを最新に保ちます。ケースをもう一度開く方法は、ありません。
- **その顧客の次の alert は、新しいケースを開きます。** 「顧客 1 人につき、open のケースは 1 つ」が見るのは、open のケースだけです。
- **人が判断したものは、計算し直しません。** すべてを採点し直すときも、ロールバックのあとで 1 つのリリースの score を採点し直すときも、閉じたケースの score と alert は、そのままにします。それらの取引は、履歴に加わるだけです。悪いリリースが出した誤った alert は、そのリリースの誤った alert として、記録に残ります。
- **False positive の割合** = false alarm として閉じたケースの alert の数 ÷ 閉じたすべてのケースの alert の数。
- **コンソール**は、2 つのボタンを担当者にだけ見せ、閉じる前に 1 回確認します。閉じたケースの一覧もあります。

### デモ用のデータの結果は、模擬のもの

合成データのケースを処理するアナリストは、いません。そこで、スクリプトが、いちばん古い open のケースから閉じます（[simulated_outcomes.py](../../../training/simulated_outcomes.py)、`make simulate-outcomes`）。

- 閉じるのは、`u-sim-analyst-N` という名前のユーザーとしてです。人がログインに使うユーザーとしては、決して閉じません。だから、結果から数えたどの数字についても、そのうちどれだけが模擬のものかを言えます。
- 判断は、合成データの正解から決めます: そのケースの alert が出た取引の 1 つが、正解で不正なら、`fraud`。模擬のアナリストは、いつも正しいです。
- 人と同じ入口を通ります（ケースを引き受け、そのあと `close_case`）。どちらのステップも、監査ログに残ります。
- アプリは、今も、正解ラベルを決して読みません。このスクリプトは、評価のスクリプトと同じ場所にあります。

## 確かめたこと（2026-12-15）

- 担当者がケースを閉じる: 結果、時刻、人がケースに記録され、その alert が閉じ、監査の行が 1 つできる。その顧客の次の alert は、新しいケースを開く。
- 拒否され、ケースは open のままで、監査の行が残るもの: 誰も引き受けていないケース、別の人のケース、ケースの作業ができない役割、知らない結果、知らないケース、2 回閉じること。
- アプリの役割は、状態、結果、alert の状態を、自分では設定できない。他人のケースについて関数を呼ぶと、断られる。
- 表の持ち主でさえ、閉じたケースを変えたり消したりできない。結果なしで閉じることもできない。Ring は、今も変えられる。
- 1 つのリリースと、全部を採点し直したあと: 閉じたケースの alert、その score、ケースの数字は、前と同じ。ほかは、すべて計算し直される。顧客のケースは 1 つ。
- API を通して: ケースを引き受ける前と、2 回閉じるときは 403。別の結果には 422。担当者には 200。ケースは、open の一覧から消え、closed の一覧に入る。
- ブラウザーで、デモ用のアナリストとして: ボタンは、ケースを引き受けたあとにだけ出る。1 回目に押すと確認が出て、2 回目で閉じる。ケースには、結果が表示される。
- 開発用のデータで、模擬の処理が、1,500 個のケースを 2 分足らずで閉じた: fraud が 994、false alarm が 506。その 4,381 件の alert のうち、654 件が false alarm のケースのもの（14.9%）。

## トレードオフ

- **押し間違いは、取り消せません。** ケースをもう一度開く機能は、作っていません。コンソールは、閉じる前に 1 回確認します。
- **結果は、2 つのうちの 1 つです。** 「判断できなかった」は、ありません。そういうケースは、open のままです。
- **1 つのケースのすべての alert に、結果は 1 つです。** 本物の不正が 1 件、害のない alert が 3 件あるケースは、4 件の alert を「正しかった」と数えます。 2026-12-18 に変更: fraud として閉じるときに、不正ではない支払いを分けられます。Alert はそれぞれ、自分の outcome を持ちます（[ADR 0046](0046-an-alert-gets-its-own-outcome-when-its-case-is-closed.ja.md)）。
- **割合は、どのケースが閉じられたかに左右されます。** 「古いものから」は、すべての alert からの無作為の抽出ではありません。
- **デモの割合は、決して間違えない模擬の処理から来ています。** 見せているのは、判断から数字までの流れで、アナリストがどれだけうまく判断するかではありません。
- **表の持ち主は、今も trigger を止められます。** このルールが成り立つのは、アプリの役割と、ふつうの文に対してです。データベースを管理する人に対しては、成り立ちません。

## コードの場所

- [src/riskcopilot/db/migrations/0018_case_outcome.sql](../../../src/riskcopilot/db/migrations/0018_case_outcome.sql): 列、`close_case`、trigger
- [src/riskcopilot/access/notes.py](../../../src/riskcopilot/access/notes.py): `close_case`。[views.py](../../../src/riskcopilot/access/views.py): `list_cases`、`case_summary`、`get_case`
- [src/riskcopilot/api/routes.py](../../../src/riskcopilot/api/routes.py): `POST /cases/{case_id}/close`。[cases.js](../../../src/riskcopilot/console/static/js/cases.js): `closeButtons`
- [src/riskcopilot/scoring/rescore.py](../../../src/riskcopilot/scoring/rescore.py): `_JUDGED`、`rescore`、`rescore_release`
- [training/simulated_outcomes.py](../../../training/simulated_outcomes.py)。[docs/evidence/simulated-outcomes.json](../../evidence/simulated-outcomes.json)
- [tests/access/test_access.py](../../../tests/access/test_access.py)、[tests/correlation/test_cases.py](../../../tests/correlation/test_cases.py)、[tests/api/test_api.py](../../../tests/api/test_api.py)
