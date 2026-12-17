# ADR 0032: 監視の数字は、2 つの場所から来る。ダッシュボードは、view を通してだけ、データベースを読む

[English](../../adr/0032-monitoring-numbers-come-from-two-places-and-a-dashboard-reads-through-views.md)

- 状態: Accepted（2026-12-15）
- 要件: OBS-03、OBS-04、DASH-01（この ADR は、数字がどこから来るかを決める。ダッシュボードは [ADR 0033](0033-dashboards-and-alert-rules-are-files-made-by-a-script.ja.md)）

## 背景

課題文は、リスクの指標（alert の件数、false positive の割合、ケースの経過日数、dispute の勝率、期限が近いもの）と、運用のダッシュボード（pipeline の健全性、遅延、エラーの割合、トークンの使用量と費用）を求めています。

求められている数字は、2 種類あります。

- **業務の数字**は、保存されたレコードについての事実です: alert が何件あるか、ケースがどれだけ古いか、どの dispute の期限が近いか。すでに PostgreSQL の中にあり、その多くは、過去にさかのぼります。
- **プロセスの数字**は、プロセスが今していることです: リクエストにどれだけかかったか、取引が score をどれだけ待ったか、イベントがいくつ待っているか。これは、どの表にもありません。

## 検討した選択肢

| 選択肢 | 業務の数字 | プロセスの数字 | 判定 |
|---|---|---|---|
| A. PostgreSQL だけ | 表から数える | プロセスが、10 秒ごとに 1 行を書く | 守って配備する置き場所が、1 つで済む。データベースが止まると、ダッシュボードは何も見えない。プロセスが、collector のすることを、作り直すことになる |
| B. Prometheus だけ | プログラムが表を読み、件数を Prometheus に差し出す | Prometheus が集める | 部品が 3 つ増える。過去を尋ねられない: デモのデータは 11 月のもので、Prometheus が知っているのは、起動してから集めたものだけ |
| **C. 両方** | 表から数える | Prometheus が集める | **採用。** どの数字も、すでにある場所に置いたまま。あいだにプログラムを置かない。A よりコンテナが 1 つ多い |

## 決定

### 業務の数字: view のスキーマと、ほかには何も読めない役割

- **スキーマ `metrics`**（migration 0019）に、表の上の view を置きます: いつ起きたか、どの種類か、何件か、いくらか。
- **どの view も、レコードや人を名指ししません。** トークンも、顧客も、加盟店も、取引や dispute の ID も、ユーザーも、自由な文章も、ありません。人が現れるのは、はい・いいえとしてだけです（「ケースが割り当てられているか」「模擬のアナリストが閉じたか」）。
- **役割 `riskcopilot_metrics`**（[reader.py](../../../src/riskcopilot/monitoring/reader.py)）は、そのスキーマを使い、その view を読めます。どの表にも、vault にも、特権のある関数にも、権限がありません。トランザクションは、既定で読み取り専用です。文は、5 秒であきらめます。接続は、多くても 5 つです。
- **列の権限ではなく、view にした理由。** 6 つの表は、害のない列と機密の列が混ざっています。また、2 つの数字には、識別子での結合が要ります（どの dispute に返答があるか、どの alert がどのケースにあるか）。View は、結合をして、結果だけを出します。
- **「今」は、アプリの時計です。** デモのデータは、2026 年 11 月の中にあります。View `metrics.clock` は、アプリが動いている時刻（`APP_NOW`）を読みます。この時刻は、役割を用意するときに、1 行だけの表に書きます。だから、期限と経過日数は、アプリが数えるのと同じように数えられます。ダッシュボードに日付を書き込むことは、ありません。
- **価格は、1 つの表にあります**（`model_prices`）。モデルの呼び出しの view が、それを使って、トークンをドルに換えます。テストが、評価のスクリプトと比べます。

### プロセスの数字: 各プロセスが、自分の数字を、専用のポートから出す

- **API** は、すべてのリクエストとその秒数を、メソッド、route、ステータスごとに数えます。**Worker** は、すべてのイベントを、それがどうなったかごとに数えます。加えて、alert、確定、そして、イベントがストリームに置かれてから確定するまでの秒数を数えます。どちらも、どのリリースで動いているかを伝えます（[metrics.py](../../../src/riskcopilot/monitoring/metrics.py)）。
- **レコードの値がラベルになることは、決してありません。** Route は、コードに書かれたままのものです（`/api/cases/{case_id}`）。どの route にも一致しないアドレスは、それが何であっても、`unmatched` として数えます。知らないメソッドや結果は、`other` になります。
- **専用のポートで、頼まれないかぎり止めてあります**（`METRICS_PORT`）: 人が使うポートではなく、テストでも使いません。ポートがふさがっていたら、プロセスは、そう伝えて、仕事を続けます。
- **待っているイベントの数は、worker ではなく、ブローカーから取ります**: トピックの長さから、consumer group が確定した分を引いたもの。Worker がいないときにも、この数は出ます。大事なのは、そのときです。
- **Prometheus** は、コンテナ 1 つで動きます（`make monitor`）。7 日ぶんか 512 MB を持ち、外には何も送らず、この機械でだけ待ち受けます。

## 確かめたこと（2026-12-15）

- 読み取りの役割として: 何かの権限がある relation は、17 個の view だけ。特権のある関数は、1 つも実行できない。表、vault、ユーザー、監査ログを読むこと、`close_case` を呼ぶこと、そしてすべての書き込みは、断られる。
- View が持つのは、一覧にある列だけ。新しい列があると、一覧に入れるまで、テストが失敗する。
- すべての view のすべての行を、ダッシュボードと同じように読む: トークンも、識別子も、個人データやカードのデータの形をした値も、ない。その後ろの表には、そういう値がある。
- `metrics.deadlines` は、同じ「今」で、dispute の作業の待ち行列と同じ件数を出す。結果ごとの alert、閉じたケース、モデルの呼び出しの費用は、表が言うものと等しい。
- 番号で開いたケースは、`/api/cases/{case_id}` として数えられる。取引の ID を含む作り物のアドレスは、`unmatched` として数えられる。リクエストが運んできたものは、Prometheus が読むものの中に、何もない。
- Worker の件数は、1 回の実行について、worker の報告と等しい（保存、重複、alert）。待ち時間は、イベントごとに 1 つ記録される。
- ノート PC で: Prometheus は、API、worker、ブローカーを「動いている」と報告する。待っているイベントのクエリは、すべてを読み終えた状態で 0 を返す。
- **数えることには、測れるほどの費用がかかりません。** 数えながら、1 秒 290 個のイベントを 90 秒: P50 34 ms、P95 44 ms、P99 45 ms。失ったものは 0。数えない場合（以前に、180 秒で測ったもの）: 35 ms、45 ms、49 ms（[scoring-delay-with-metrics.json](../../evidence/scoring-delay-with-metrics.json)）。

## トレードオフ

- **見る場所が 2 つあります。** アプリの横で動かすものも、2 つあります。
- **読み取り専用は、役割の既定で、壁ではありません。** セッションは、それを切れます。書き込みを止めているのは、この役割に、何かを書く権限がないことです。
- **業務の数字には、データベースが要ります。** データベースが止まると、そのパネルは空になります。プロセスの数字は、残ります。
- **イベントから確定までの待ち時間は、ブローカーがメッセージに付けた時刻から数えます。** Worker が起動する前にストリームにあったイベントは、その待ち時間の全体を示します。これは事実ですが、再起動のあとには、心配な数字に見えることがあります。
- **データベースの持ち主が、役割を作れる必要があります。** 管理されたデータベースでは、プロバイダーの管理画面が要るかもしれません。
- **Dispute の勝率は、dispute を受け取った週ごとです。** いつ決着したかは、保存していません。
- **API のポートは、worker の数字も、0 のまま出します。** 両方が、1 つのモジュールから来るからです。

## コードの場所

- [src/riskcopilot/db/migrations/0019_metrics_views.sql](../../../src/riskcopilot/db/migrations/0019_metrics_views.sql): view、`model_prices`、`dashboard_clock`
- [src/riskcopilot/monitoring/reader.py](../../../src/riskcopilot/monitoring/reader.py): `ensure_reader`。`METRICS_DB_PASSWORD` が設定されていると、[migrate.py](../../../src/riskcopilot/db/migrate.py) がこれを呼ぶ
- [src/riskcopilot/monitoring/metrics.py](../../../src/riskcopilot/monitoring/metrics.py): 数字の系列、`serve`、`observe_request`、`WorkerMetrics`
- [src/riskcopilot/api/main.py](../../../src/riskcopilot/api/main.py): `measured`。[worker.py](../../../src/riskcopilot/worker.py): `run(..., metrics=)`。[bus.py](../../../src/riskcopilot/stream/bus.py): `Message.published_ms`
- [ops/prometheus/prometheus.yml](../../../ops/prometheus/prometheus.yml)、[compose.yaml](../../../compose.yaml)（`prometheus`）、[Makefile](../../../Makefile)（`monitor`）
- [tests/monitoring/test_metrics.py](../../../tests/monitoring/test_metrics.py)、[tests/scoring/test_worker_scoring.py](../../../tests/scoring/test_worker_scoring.py)、[tests/api/test_api.py](../../../tests/api/test_api.py)
