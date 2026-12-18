# 残存リスクの一覧

[English](../risks.md) の日本語版です。用語は課題文の英語のまま書きます。

作ったもののあとに残っているリスクを挙げます。それぞれについて、起きやすさ、起きたときの影響、いま抑えているもの、提案する対策、担当を書きます。これは 1 人のエンジニアの試作なので、担当は顧客の部門です: **Platform**（開発と運用）、**Security**、**Risk operations**（アナリストとそのリーダー）、**Data science**、**Compliance**。

起きやすさと影響は、測った値ではなく判断です: **High**、**Medium**、**Low** と、その理由を書きます。テストや訓練で実際に現れたリスクには、証拠へのリンクを付けます。単に作っていないものは [exceptions.md](exceptions.ja.md) にあります。この一覧は、「何が悪い方向に転びうるか」です。

原因が同じリスクは、1 行にまとめています。顧客のデータ・決まり・判断に左右されるものは、ここで作り足してもなくなる欠点ではありません。本番に入る前に確認する仮定として、[2 つめの表](#本番に入る前に顧客と確認する仮定) に書きます。

| # | リスク | 起きやすさ | 影響 | いま抑えているもの | 提案 | 担当 |
|---|---|---|---|---|---|---|
| R1 | **Release がすべての gate を通り、gate が見たことのない取引で誤る**: 正常な顧客を alert にする、または fraud を見逃す。前者は訓練で実際に起きた: ルールの変更が、セール日に正常な顧客を alert にした | Medium: gate が知っているのは、自分のラベルつきデータだけ | High: 正常な顧客に印が付き、アナリストがあふれる。または、損失が数週間後にチャージバックで分かる | quality gate が、ラベルつきデータでの recall を 0.80 に保つ。セール日も、いまは gate に入っている。Grafana の 2 つの rule を 1 分ごとに評価している: 最新の release が前の release の 2 倍の頻度で alert を出していないか、週ごとの precision と recall が下限を下回っていないか（[ADR 0033](../adr/0033-dashboards-and-alert-rules-are-files-made-by-a-script.md)、[ADR 0035](../adr/0035-model-drift-is-read-from-outcomes-chargebacks-and-the-spread-of-scores.md)）。訓練では、健康の検査が悪い release を 6 秒で見つけ、rollback と修復は 17 秒だった（[postmortem](../postmortems/2026-12-15-rule-change-alerts-on-good-customers-on-a-sale-day.md)） | rule が人を呼び出すための連絡先。前の release より alert が大きく減った場合の、同じ比較。新しい release は、まず一部の取引を scoring する。事故のたびに、その取引を gate のデータに足す | Platform、Data science |
| R2 | **Worker 1 つでは、ピークに耐えない。** 1 秒 約 1,000 件を scoring する。ピークは 10,000 件。長い急増で case が遅れる: 30 秒の急増のあと 17,448 件がたまり、遅延は 17 秒になった（目標は 30 秒）。worker を複数にすると、端末ごと・加盟店ごとの件数（いまは 1 つの worker のメモリにある）を、それぞれが一部しか見ない | いまの作りでは High | セールのときに High: score が遅れて届く。顧客をまたいで広がる fraud を拾う件数が、分かれてしまう | 列が伸びても、何も失わない（測った）。列は、1 秒 約 1,000 件で消化される。worker が 1 つなので、件数は欠けていない | [戦略](../evidence-pack.md#the-way-to-10000-transactions-a-second-with-a-score-in-100-ms-p99) の 7 つの段階を、1 つ測ってから次へ: 待ちの件数で worker を増やす。件数のための共有の置き場所を、最初に試作して測る。score を保存の前に配る | Platform、Data science |
| R3 | **ブローカーの機械が失われ、イベントを失う。** 試作は、ブローカー 1 台で複製がない | 試作では、起きれば確実。本番の 3 台なら Low | High | ブローカーがメッセージを確認してから、ingestion は先へ進む。ブローカーのプロセスを kill しても、何も失わなかった（[failure-drills.json](../evidence/failure-drills.json)） | ブローカー 3 台。メッセージは、3 台すべてに載ってから確認する。確認されなかったものは、ゲートウェイが送り直す | Platform |
| R4 | **モデルの provider が、止まる・遅くなる・高くなる。** | Medium | scoring には Low（モデルを使わない）。反論文と copilot には Medium | 失敗し続ける provider は、breaker が呼ぶのをやめる。人には 0.02 秒で平易な文を返し、反論文は決まった文に切り替わって、そう明記する（[failure-drills.json](../evidence/failure-drills.json)）。copilot の P95 は 5.3 秒（目標 8 秒）。明らかな道具を、モデルより先に実行するため（[ADR 0041](../adr/0041-the-copilot-runs-the-tools-a-question-plainly-needs-before-the-model-is-asked.md)）。カードのデータを求める質問と拒否は、コードがすぐに答える。呼び出しの回数・失敗・秒数・費用は、目的ごとに Operations の dashboard に出ている（[ADR 0033](../adr/0033-dashboards-and-alert-rules-are-files-made-by-a-script.md)）。ほかの人が届く環境には、1 日の呼び出しの上限がある | 2 つめの endpoint。P95 を 20 回答より多い標本で測る。答えを、書かれるそばから見せる | Platform |
| R5 | **敵意のある内容が入ってくる: モデルを誘導する文、または害のあるファイル。** | 成功は Low。試みは必ずある | Medium: アナリストの前に、誤解を招く下書きが出る。そこから action は起きない。害のあるファイルが届くのは intake までで、人には届かない | 文: 指示に見える部分は、英語も日本語も、取り除いて記録する。文書は「データ」として囲う。主張は 1 つずつ出典と突き合わせる。モデルには、何かを変える tool がない。下書きは、必ず人が読む。仕込んだ injection は、security gate に入っている。ファイル: 先頭のバイトで判定した 3 つの形式、5 MB、回数の上限。API はファイルを開かない。intake は文字を取り出して、ファイルを消す。渡された source file は中身で調べ、プログラム、動く内容を持つ PDF、フォルダの外に書き出すアーカイブは、丸ごと断る（[ADR 0037](../adr/0037-a-handed-over-file-is-inspected-before-anything-is-admitted.md)）。敵意のあるファイル 14 個を渡した: 攻撃はすべて止まり、仕込んだ値 13 個のうち、あとで読めるものは 0（[attack-pack.json](../evidence/attack-pack.json)） | intake の前に、マルウェアの検査。intake を隔離した環境で動かす。取り除いた部分の確認 | Security |
| R6 | **自由記述に、氏名が残る。** 仕込んだ氏名は1つも残らない（苦情 10,000 のうち 0、evidence 188 のうち 0）。case が知らない氏名が英語以外で書かれた場合は、検出器だけが頼り | Medium | Medium: メモや苦情の中で、トークンの隣に氏名が 1 つ | case から分かっている氏名は、正確に消す。形のある値（メール、電話、口座、カード）は、ルールで消す: 残ったものなし（[text-protection-leak-rate.json](../evidence/text-protection-leak-rate.json)） | 顧客の言語のための検出。保存した文を抜き取って確認する | Security |
| R7 | **トークンの鍵が漏れ、カード番号が復元される。** カードのトークンは、最初の 6 桁と下 4 桁の隣に置いてある。鍵があれば、あいだの 6 桁を総当たりで試せる | 試作では Low（合成のカード。鍵は、staging では key vault、手元では local のファイル）。本番で鍵がソフトウェアの中に残れば Medium | High: 保存してあるカードのすべて | 鍵つきのハッシュ（HMAC-SHA256）。PCI DSS が、この場合の対策として挙げているもの。staging では、鍵は Azure Key Vault にあり、コンテナは managed identity として読む（[ADR 0036](../adr/0036-staging-on-azure-container-apps-deployed-by-the-pipeline.md)）。手元では、鍵は `make setup` が生成し、コミットしない（シークレットの scan が履歴まで見る） | ゲートウェイの edge でトークンにして、このシステムが鍵を持たないようにする。鍵は HSM の中。鍵の入れ替え（[production-design.md](../more/production-design.md#key-management-and-the-scope-of-card-data-rules)） | Security |
| R8 | **データベースの owner の役割を持つ人が、audit log を書き直す、または vault を読む。** | Low | High | API と worker が使う役割は、audit の行を足すことしかできず、vault の行を直接は読めない。vault の値は、鍵がなければ暗号文。鎖の全体を作り直さずに変えた行は、検査で見つかる | 鎖のいちばん新しいハッシュを、システムの外に書く。owner での操作は、記録が残る緊急用の手続きを通してだけ | Security |
| R9 | **本物の payout や返金が、途中で失敗する。** simulator は必ず答える。本物のシステムは、時間切れになり、2 回答える。これらのシステムを stub にすることは、課題文が認めている | Medium | High: お金が 1 回多く動く、または動かない | action にはキーがあり、1 回しか動かない。取り消しは、独自の承認を持つ、別の action | ゲートウェイの記録と突き合わせる作業。本物のサービスに対して、時間切れと再試行を試す | Platform |

## 本番に入る前に顧客と確認する仮定

顧客から聞き取る時間はなかったので、4 つのことを仮定しました。どれも、顧客のデータ・決まり・判断が要ります。どれも、答えが変わっても、変わるのは設定かデータのファイルで、設計ではないように作ってあります。

| # | 仮定したこと | 違っていた場合 | いま抑えているもの | 確かめ方 | 担当 |
|---|---|---|---|---|---|
| C1 | **データセットが、顧客の取引の代わりになる。** データは合成で、fraud が 15% を占める。本物の取引よりずっと多い | 数字は違う（これは確実）。方法は変わらない。しきい値とモデルを作り直す | 名指しした手口は、モデルが何と言おうと、ルールが拾う。しきい値は、固定の score からではなく、決めた alert の件数から決まる | 顧客のデータで学習し直す。本番に入れる前に、いまのシステムの横で、何もせずに動かして比べる | Data science |
| C2 | **チームは、1 日 400 件の alert を見られる。** 件数は私たちが決めた（[requirements.md](../more/requirements.md) の仮定 A-01）。しきい値は、そこから決まる | 多すぎればアナリストが溺れ、少なすぎれば fraud が通る | 件数は 1 つの設定で、しきい値はそこから導く | risk operations と合意する。確認された fraud と照らして、毎月見直す | Risk operations |
| C3 | **模した reason code と evidence の決まりが、ネットワークのものの代わりになる。** | 反論文が退けられる、または弱くなる | evidence の決まりは、コードではなくデータ。主張は、必ず出典を挙げる | ネットワークの規則集を、データとして読み込む。何かを送る前に、人が承認する | Risk operations |
| C4 | **支払いのデータと個人データの決まりの、私たちの読み方が正しい。** 設計の中の対応づけは私たちのもので、評価者のものではない | 評価で指摘を受け、やり直しになる | カード番号を保存しない。データを必要なものに絞る。設計は、すべてをインドに置く | カードデータについての評価。RBI の保管と DPDP Act については、顧客の compliance のチーム | Compliance |
