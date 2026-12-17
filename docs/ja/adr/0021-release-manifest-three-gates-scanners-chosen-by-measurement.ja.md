# ADR 0021: リリースは部品の一覧（manifest）。3 つの gate が並んで動き、すべて通ったときだけリリースを作る。スキャナーは、候補を実際に動かして選んだ

[English](../../adr/0021-release-manifest-three-gates-scanners-chosen-by-measurement.md)

- 状態: Accepted（2026-12-14）
- 要件: CICD-01 〜 CICD-10、MD-03、DRILL-03、NFR-21、EVAL-01 〜 EVAL-05

## 背景

課題文は、「すべての gate を通ったときだけ、build から staging へ昇格させる CI/CD」を求めています。gate は 3 つです。

- functional gate
- security gate（「静的解析、依存のスキャン、シークレットのスキャン、カードデータの漏えいテスト、アクセス制御の negative test」）
- quality gate（「precision / recall、不正グループの検出の精度、引用の忠実さのしきい値」）

加えて、「gate の種類ごとに、わざと止めた実行を 1 つ」を求めています。

このステップまで、pipeline は、すべてを動かす 1 つのジョブでした。「版」が何を指すのかも、どこにも書かれていませんでした。不正のモデルはファイル、しきい値はそのファイルの中、ルールはコード、プロンプトはコードの中の文章、承認の上限はデータベースの 1 行です。commit がこれらすべてを指すのは、たまたまにすぎませんでした。

## 検討した選択肢

**リリースとは何か**: commit だけ。commit とイメージのタグ。または、動きを決めるすべての部品を、版とハッシュで挙げた manifest。

**Gate の動かし方**: ジョブを 1 つずつ順に。または、3 つのジョブを並べ、3 つすべてを必要とする 4 つ目のジョブを置く。

**どのテストがどの gate に属するか**: テストのファイルごとに印を書く。1 か所の 1 つの決まりで、テストの場所と名前から決める。または、フォルダーを分ける。

**全データが使えない CI で、quality gate は何を測るか**（全データにはダウンロードが要る）: 何も測らない（リポジトリの報告を信じる）。報告だけを見る。または、小さいデータセットを CI で測り、加えて、全データの報告がこのリリースのものかを確かめる。

**どのスキャナーを使うか**: 静的解析は、ruff のセキュリティのルール、Bandit、Semgrep。依存は、pip-audit、OSV-Scanner、Trivy。シークレットは、Gitleaks、detect-secrets、TruffleHog。

## 決定

- **リリースは manifest です**（[manifest.py](../../../src/riskcopilot/release/manifest.py)）: 不正のモデル（版、ファイルのハッシュ、しきい値）、ルール（コード・数値・ルールの score から計算した名前）、2 つのプロンプト（版と、文章のハッシュ）、承認の上限、言語モデル、embedding のモデル、chunker、最後の migration。シークレットは 1 つも入っていません。
- **プロセスは、起動のときに自分を manifest と照らし合わせ、違っていれば起動しません。** API は、すべてを比べます。worker は、scoring が使うもの（モデル、ルール、migration）だけを比べます。worker は、今も言語モデルのコードを読み込みません。manifest がない場所（開発者の機械、テスト）では、照らし合わせをしません。`/health` は、どのリリースが動いているかを答えます。
- **3 つの gate を並べ、そのあとにリリース。** リリースのジョブは、3 つすべてを必要とし、リリース用の 2 つのブランチでだけ動きます。各 gate を通った実行のアドレスを manifest に書き、manifest を中に入れてイメージを作り、イメージ自身の照らし合わせを動かします。
- **1 か所の 1 つの決まりが、すべてのテストを gate に割り当てます**（[tests/conftest.py](../../../tests/conftest.py)）。
  - security: フォルダーで決まるもの（protection、access、console、ログの安全、信頼できない文章）と、名前で決まるもの（planted、leak、injection、card number、refusal、denial、unmask、protection、モデルに渡すもの）
  - quality: quality のフォルダーと、訓練のテスト
  - functional: それ以外のすべて

  どの gate にも属さないテストはありません: functional 320、security 212、quality 13。
- **Quality gate は、小さいデータセットで測り、全データの報告を確かめます**（[test_quality_gate.py](../../../tests/quality/test_quality_gate.py)。しきい値は [gates.py](../../../src/riskcopilot/release/gates.py)）。CI では、出荷するモデル・ルール・しきい値のままで、次のものを測ります: alert の recall と precision、仕込んだ不正グループ、証拠の判定、出典に支えられた主張。リポジトリからは、全データの報告を読みます。報告は、このリリースのモデルの版、しきい値、プロンプトの版、言語モデルを載せていて、しきい値を満たしていなければなりません。だから、モデルを変えたのに、全データでの評価をやり直していないものは、通りません。
- **スキャナー: ruff のセキュリティのルール（すでに使っている）、pip-audit、そして自前のルールを 1 つ足した Gitleaks。** 下の計測から選びました。
- **シークレットのスキャンが読むのは、リリースしようとしている commit の履歴です。すべてのブランチの履歴ではありません。** 最初の版は、すべてのブランチを読んでいました。そのため、わざと偽のパスワードを入れたブランチが、ほかの 3 つのブランチの security gate を止めました（止まった実行を参照）。gate が判定するのは、目の前のリリースです。別のブランチにあるシークレットは、そのブランチ自身の実行が止めます。

## 測った結果（2026-12-14）

**候補**を、GitHub の runner の上で、仕込んだ例とリポジトリに対して動かしました（[scanner_comparison.py](../../../scripts/scanner_comparison.py)、[scanner-comparison.json](../../evidence/scanner-comparison.json)）。仕込んだもの: 安全でないコード 8 個、脆弱性が公表されている古いパッケージ 5 個、作り物のシークレット 5 個。

| 種類 | 道具 | 見つけた仕込み | リポジトリでの指摘 | 秒（仕込み、リポジトリ） |
|---|---|---|---|---|
| 静的解析 | ruff、セキュリティのルール | 8 個中 8 個 | 0 | 0.1、0.1 |
| | Bandit | 8 個中 8 個 | 8 | 0.3、0.6 |
| | Semgrep（`p/python` のパック） | 8 個中 2 個 | 1 | 2.4、4.9 |
| 依存 | pip-audit | 5 個中 5 個 | 0 | 0.7、2.1 |
| | OSV-Scanner | 5 個中 5 個 | 0 | 16.2、0.7 |
| | Trivy | 5 個中 5 個 | 0 | 31.2、25.0 |
| シークレット | Gitleaks | 5 個中 4 個 | 6。allowlist を入れると 0 | 2.0、1.5 |
| | Gitleaks と自前のルール | 5 個中 5 個 | 0 | 0.5、2.0 |
| | detect-secrets | 5 個中 4 個 | 22 | 0.3、7.4 |
| | TruffleHog | 5 個中 0 個 | 0 | 4.9、1.9 |

それぞれの選択を決めたもの:

- **静的解析: ruff。** Bandit も、同じ 8 個を見つけました。Bandit がリポジトリで挙げた 8 件は、ruff の同じルールがすでに挙げていて、確認も済んでいる 8 つのクエリです（列の名前が固定で、その場所に印を付けてある）。Bandit を足しても、同じ行に印を付ける 2 つ目の方法が増えるだけです。Semgrep の一般的な Python のパックは、8 個中 2 個を見つけました。また、件数をログに出す 1 行を、認証情報の漏えいとして報告しました。
- **依存: pip-audit。** 3 つとも、5 個すべてを見つけました。pip-audit はコンテナが要らず、リポジトリの lock された 116 個のパッケージでは、いちばん速かったです。
- **シークレット: Gitleaks。** Gitleaks と detect-secrets は、作り物のシークレットを 1 個ずつ見落としました（Gitleaks は引用符つきのパスワード、detect-secrets はデータセット独自の形式の gateway の鍵）。また、detect-secrets は、テストの fixture の中の作り物の値を 22 件報告しました（Gitleaks は 6 件）。引用符つきのパスワードのルールを 1 つ足して、Gitleaks の穴をふさぎました。TruffleHog は、1 つも見つけませんでした。TruffleHog は、既知のサービスの認証情報を探して、そのサービスに照会します。仕込んだシークレットは、わざと、どの本物のサービスの形式にもしていません。

**小さいデータセットでの gate**（出荷するモデル、ルール、しきい値のまま）:

| 測るもの | しきい値 | 小さいデータセット、CI で | 全データ、リポジトリの報告 |
|---|---|---|---|
| Alert の recall | 0.80（課題文） | 0.82 | 0.92 |
| Alert の precision | 0.40（後戻りを防ぐための下限） | 0.45 | 0.71 |
| 見つけた仕込みの不正グループ、誤った不正グループ | 5 つ中 3 つ、0 | 5 つ中 5 つ、0 | 5 つ中 5 つ、0 |
| ラベルどおりに判定された証拠 | 0.90 | 1.00（証拠のある dispute 19 件中 19 件） | 1.00（94 件中 94 件） |
| 下書きの手紙の主張のうち、出典に支えられたもの | 1.00 | 1.00（代役のモデル） | 通ったと報告（本物のモデル） |

## トレードオフ

- **小さいデータセットでの数字は、全データより低いです。** 元になる取引が、公開データセットの代役だからです。recall のしきい値 0.80 は、ぎりぎりで満たしています（0.82）。小さいデータセットで recall を 2 ポイント下げる変更は、全データではまだ十分に上回っていても、リリースを止めます。
- **Precision のしきい値は、こちらで決めたものです。** 出荷するモデルが小さいデータセットで出す値より、下に置いてあります。課題文が数字を示しているのは、recall だけです。
- **全データの報告の検査は、ファイルの検査です。** 報告がこのリリースの版を載せていることは分かります。正直に作られたかどうかは分かりません。全データでの評価を CI で動かすには、公開データセットを CI に置く必要があります。
- **出典に支えられた主張は、CI では代役のモデルで測ります。** これで測れるのは、モデルのまわりの検査です。本物のモデルの結果は、その報告にあります。
- **仕込んだ例は少なく、こちらで選んだものです**（8 個、5 個、5 個）。この例について各道具が何をするかは分かります。一般にどれだけ優れているかは分かりません。別のルールのパックを使った Semgrep や、本物のプロバイダーの鍵に対する TruffleHog なら、違う結果になるでしょう。
- **Gitleaks は、版を固定したコンテナのイメージから動かします。** ほかの 2 つのスキャナーには、コンテナが要りません。
- **誰もリリースしないブランチにだけあるシークレットは、リリース用のブランチの gate からは見えません。** そのブランチを push したときに見つかります。すべてのブランチを定期的にスキャンすれば、この穴はふさがりますが、作っていません。
- **イメージは作りますが、まだ registry に push しておらず、配備もしていません。** staging への昇格は設計済みで（リリースのジョブが、その場所になる）、配備についての決定を待っています。（訳注: その後、[ADR 0036](0036-staging-on-azure-container-apps-deployed-by-the-pipeline.ja.md) で配備した。）
- **Manifest は、データを含みません。** リリースが、どのデータセットとどの検索の索引の上で動くかは、入っていません。

## コードの場所

- [src/riskcopilot/release/manifest.py](../../../src/riskcopilot/release/manifest.py): `components`、`build`、`differences`、`database_differences`、`check_at_startup`
- [src/riskcopilot/release/__main__.py](../../../src/riskcopilot/release/__main__.py): `show`、`build`、`verify`
- [src/riskcopilot/release/gates.py](../../../src/riskcopilot/release/gates.py): quality gate のしきい値
- [src/riskcopilot/api/main.py](../../../src/riskcopilot/api/main.py)、[src/riskcopilot/worker.py](../../../src/riskcopilot/worker.py): 起動のときの照らし合わせ
- [.github/workflows/ci.yml](../../../.github/workflows/ci.yml): 3 つの gate と、リリースのジョブ。[.github/actions/setup/action.yml](../../../.github/actions/setup/action.yml): どの gate にも必要なもの
- [tests/conftest.py](../../../tests/conftest.py): `pytest_collection_modifyitems`。どのテストがどの gate に属するか
- [tests/quality/test_quality_gate.py](../../../tests/quality/test_quality_gate.py)、[tests/release/test_manifest.py](../../../tests/release/test_manifest.py)
- [.gitleaks.toml](../../../.gitleaks.toml)、[Makefile](../../../Makefile)（`scan-dependencies`、`scan-secrets`）、[Dockerfile](../../../Dockerfile)（イメージの中の manifest）
- [scripts/attack_pack_evidence.py](../../../scripts/attack_pack_evidence.py): 敵意のあるファイル。security gate の最後のステップ（2026-12-16 に追加。[report.ja.md](../vuln/report.ja.md)）
- [scripts/scanner_comparison.py](../../../scripts/scanner_comparison.py)、[.github/workflows/scanner-comparison.yml](../../../.github/workflows/scanner-comparison.yml)
