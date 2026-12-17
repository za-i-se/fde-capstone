# ADR 0040: 管理者は、コンソールから、ソースのファイルを渡す。Intake が、検査し、取り込み、採点する

[English](../../adr/0040-an-administrator-hands-source-files-over-in-the-console.md)

- 状態: Accepted（2026-12-16）。ADR 0026（ファイルは開かずに受け取り、intake が読む）、ADR 0036（Azure Container Apps の staging）、ADR 0037（渡されたファイルは、何かを受け入れる前に検査する）の上に作ります。
- 要件: ING-01 〜 ING-05 と ING-08 〜 ING-10（課題文のすべてのソース。加盟店の証拠は除く。証拠は、その dispute に対して出す）、SEC-19（外から届くものは、データ）

## 背景

課題文のソース（取引、2 つのネットワークのチャージバックのファイル、端末のログ、苦情、ポリシー）を取り込めるのは、フォルダーからだけでした。コマンドか、ファイル共有を見張る intake が取り込みます。銀行のファイル転送は、そういう形で届きます。しかし、デモのときや、サーバーのシェルを持たないチームにとっては、ファイルは、仕事をする場所で渡せなければなりません: コンソールです。その同じファイルも、ADR 0037 の検査を通る必要があります: 置いてはいけない場所にカード番号があるファイル、動く中身のあるファイル、プログラムは、丸ごと断ります。悪い行は、止めます。

Staging には、イベントストリームも、worker もありませんでした（ADR 0036）: ストリームに出した取引は、採点されないままだったはずです。2026-12-16 からは、staging に両方があり、そこでは、intake がストリームに出します（[ADR 0043](0043-staging-runs-the-event-stream-the-worker-and-the-dashboards.ja.md)）。Intake の中で採点するのは、今も、ほかのすべての場所での既定です。

## 検討した選択肢

1. **API が、リクエストの中で、ファイルを読んで取り込む。** ステップは 1 つで、答えがすぐに返ります。ただし、API が、知らない人が送ったものを開き、ingestion の権限（持ち主の役割）を持ち、大きなファイルでは数分待つことになります。
2. **API は、ファイルを開かずに保存する。Intake が、検査して、取り込む**（加盟店の証拠と同じ。ADR 0026）。API は、自分の狭い権限のままです。人には、数秒後に結果が見えます。
3. **Intake がすでに見張っているファイル共有に、アップロードする。** API に新しいコードは要りません。ただし、人にストレージの鍵が要ります。また、誰が何を渡したかの記録が残りません。

## 決定

選択肢 2 にします。

- **ソースのファイルを渡し、一覧を見られるのは、管理者だけです**（`submit_source_files`。管理者の役割の、新しい権限）。アナリストと加盟店には 403 が返り、監査ログに記録されます。
- **API**（`POST /api/source-files?name=...`。本文がファイル）は、次のものを確かめます: 大きさ（5 MB）。名前が、受け取りの窓口が読む種類の 1 つであること（`.csv .json .jsonl .xml .txt .eml .pdf .zip`。名前は、ファイルの行き先を決めるだけで、判断するのは中身）。1 時間に 30 個までの上限。そのあと、`source_files` に 1 行を書きます（状態 `received`、大きさ、SHA-256、誰が）。ファイルは、開かずに、受け取り箱に `source-<ID>__<名前>` として書きます。モードは 600 で、`O_EXCL` を使います。名前のフォルダーの部分と、変わった文字は、取り除きます。
- **Intake** は、回ごとに、待っているファイルを 10 個まで取ります。中身が前に取り込まれたものと同じファイルは、`seen_before` にします。そうでなければ、受け取りの窓口（ADR 0037）が検査し、取引とチャージバックをこちらの形式にそろえて、ingestion に渡します。結果は、行に書きます（`taken_in`、`refused`、`held`、`failed`）。件数と、見つけたものの種類（たとえば、保護した `CARD_NUMBER ×3`）を書きますが、値は決して書きません。そのあと、ファイルを消します: 断ったファイルには、カード番号が入っているかもしれません。残していないファイルは、漏れません。
- **ファイルが何であるかは、中身で決めます**（受け取りの窓口。フォルダーの経路と共通）。
  - 取引: 取引の ID、金額、時刻が見つかる、CSV、JSON の配列、JSON Lines
  - チャージバック: ネットワーク A の CSV（`dispute_id`、`reason_code`、`txn_id`）か、ネットワーク B の XML（`<ChargebackFile>`）
  - 端末とゲートウェイのログ: `event_id`、`ts`、`source`、`event` を持つ JSON か JSON Lines。数字と、入れ子のオブジェクトは、そのまま渡す
  - 苦情: `complaint_id`、`received_at`、`body` を持つ JSON か JSON Lines。メール（`.eml`）。名前は、`EML-` と、ハッシュの 12 文字にする。同じメールが、1 つの苦情になるようにするため。ふつうの文章。渡されたときに受け取った、1 つの苦情として扱う（`TXT-` とハッシュ。最初の短い行が件名）
  - リスクのポリシー: PDF。ID は、名前が ID で始まっていれば、名前から取る（`POL-021 Refund limits.pdf` -> `POL-021`、題名は "Refund limits"）。そうでなければ、ハッシュから作り、そのことを書き留める。文章は、こちらのポリシーの決まった形式（冒頭の 6 行と、見出しつきの節）に従って、節に切る
  - 画像は、保留にする: 画像は加盟店の証拠で、その dispute に対して出すものだから（ADR 0026）
- **苦情とポリシーは、同じ回のうちに検索できるようになります。** 新しい文書を、すぐに文に切ります（キーワード検索に入る）。ベクトルの索引は、あれば、最新にします。なければ、あとで `make index` がベクトルを足します。
- **取引は、同じ回のうちに採点します。** Ingestion が、メモリの中のストリームに出します。Worker 自身のループが、そこから、アプリ用の役割で、採点し、保存し、alert を出します。同じコードが、ローカルでも staging でも、ブローカーがあってもなくても動きます。
- **コンソール**は、管理者に "Source files" の画面を見せます: フォームと、最近のファイルの表。表には、状態、見つけたもの、採点がしたことが出ます。ファイルを読んでいるあいだは、3 秒ごとに一覧を読み直します。

## 確かめたこと（2026-12-16）

- テスト: 管理者のファイルは、開かれず、非公開のまま待つ。アナリストと加盟店は、どちらの操作も断られる。空のファイルと `.exe` は、断られて記録される。2 件の支払いは、1 回のうちに、検査され、トークンにして取り込まれ、採点される。ファイルは消える。`.csv` という名前のプログラムは、断られる。同じ中身の 2 回目は、`seen_before` になる。一覧に、カード番号は決して出ない（[test_source_files.py](../../../tests/access/test_source_files.py)、[sources.test.mjs](../../../tests/console/sources.test.mjs)）。
- 第 2 段階のテスト: JSON Lines のログと苦情は、型を保つ。2 回送られたメールは、1 つの苦情になる。文章は、件名つきの苦情になる。PDF は、名前から、ポリシー POL-021 になる。別の PDF は、ID を付けられ、そのことが伝えられる。JSON と JSON Lines の取引は、取引として取り込まれる。画像と、知らない表は、保留になる。本物の ingestion を通して、2 つのログのイベントが保存され、メールの苦情とポリシーが、検索用の文を持つ文書になる（[test_receiving.py](../../../tests/receiving/test_receiving.py)、[test_source_files.py](../../../tests/access/test_source_files.py)）。
- ローカルで、API を通して: アナリストには 403 が返った。管理者の 3 件の支払いは、取り込まれ（カード番号 3 個を保護）、採点され、保存された。`run.csv` という名前のシェルスクリプトは、断られた。`tool.exe` は、すぐに断られた。一覧に、カード番号はなかった。

## トレードオフ

- **ポリシーの ID は、文章からではなく、ファイルの名前から取ります。** "Policy ID:" を探すために PDF を読むと、ingestion より前に、ファイルを開くことになります。代わりに、管理者が、ファイルに名前を付けます。決まった形式に従っていない PDF は、保存されますが、検索用の文が 1 つもできないことがあります。
- **ふつうの文章は、いつも苦情として扱います。** 苦情ではないメモも、苦情として取り込まれます。ここでファイルを渡すのは、管理者だけです。
- **原本は、残しません。** 断ったファイルを、もう一度見ることはできません。残るのは、結果と、見つけたものの種類です。もう一度確かめるには、送った人が、送り直します。
- **Intake の中での採点は、** 取引のあるファイルごとに、データベースから scorer の状態を作り直します。この量なら、かかるのは数秒で、数分ではありません。本番のシステムなら、ストリームに出して、worker に採点させます。
- **5 MB の上限は、API のすべてのアップロードの上限です。** 銀行の 1 日ぶんのファイルは、もっと大きく、ファイル転送の経路で扱うものです。

## コードの場所

- [access/source_files.py](../../../src/riskcopilot/access/source_files.py): `submit`、`listing`、`safe_name`、`path_name`
- [receiving/console.py](../../../src/riskcopilot/receiving/console.py): `take_in_source_files`、`summary`、`status_of`。メモリの中での採点は `_score`、検索の索引は `_index`
- [receiving/shape.py](../../../src/riskcopilot/receiving/shape.py): `what_it_is`、`json_records`、`complaint_email`、`complaint_text`、`policy`。[receiving/__main__.py](../../../src/riskcopilot/receiving/__main__.py): `_document`、`_hand_on`、`write_files`
- [ingestion/intake.py](../../../src/riskcopilot/ingestion/intake.py): intake の 1 回の処理が、`take_in_source_files` を呼ぶ
- [api/routes.py](../../../src/riskcopilot/api/routes.py): `hand_over_source_file`、`source_file_list`
- [db/migrations/0028_source_files.sql](../../../src/riskcopilot/db/migrations/0028_source_files.sql)
- [console/static/js/sources.js](../../../src/riskcopilot/console/static/js/sources.js)。メニューの項目は [app.js](../../../src/riskcopilot/console/static/js/app.js)
- [access/roles.py](../../../src/riskcopilot/access/roles.py): `SUBMIT_SOURCE_FILES`
