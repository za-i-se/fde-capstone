# ADR 0011: 文書は、表を意識して読む。OCR の文章は、厳しく保護する。名前は、案件から取る

[English](../../adr/0011-reading-documents-pdf-tables-and-strict-ocr.md)

- 状態: Accepted（2026-12-13）
- 要件: ING-06、ING-07、ING-10、ING-11、SCH-14、SEC-14、SEC-19、LEAK-04、LEAK-05、EVAL-06

## 背景

加盟店の証拠は、PDF とスキャンした画像で届きます。ポリシーは、PDF です。保護する前に、文章を取り出さなければなりません。そして、取り出し方が、保護の効き方を決めます。ステップ 2 の計測では、文章の保護だけだと、証拠の中の顧客の名前 188 件のうち 16 件が読めるまま残りました（ADR 0008）。加盟店のサポートのメモにある名前で、ラベルの付いた項目がないものです。持ち主の方針は、「漏れは、宣言するのではなく、防ぐ」です。

## 検討した選択肢

**PDF の文章**

1. **pypdf で、素の文章として取り出す。** 小さく、テストですでに使っています。ただし、フォームの項目が "Customer Vedant Doctor" のように出てきます。ラベルと値がつながるので、「ラベルのあとの名前」を見つけるルールに、手がかりがありません。
2. **PyMuPDF。** 速く、表も扱えます。ただし、AGPL ライセンスです。
3. **pdfplumber**（MIT）。表を見つけて、セルを返します。だから、項目を "Customer: Vedant Doctor" の形に書き戻せます。

**スキャンした画像**

1. 読まない。中身なしで登録する。
2. **Tesseract** を、pytesseract から使う: ローカルのプログラムで、サービスではなく、ページごとの費用もありません。
3. クラウドの OCR か、画像を読める LLM: 平文の画像が、保護の前に、信頼の境界の外へ出ます。

## 決定

- **PDF は、pdfplumber で読みます。** 表は分解します。2 列の表は "ラベル: 値" の行に、それより広い表は "セル | セル" の行にします。表の外の文章は、読む順番を保ち、段落の折り返された行をつなぎます。生成したデータセットでは、証拠の PDF 180 個とポリシー 20 本のすべてで、取り出した文章が、印刷された文章と一致します（空白を除く）。
- **画像は、Tesseract が入っていれば、それで読みます。** 入っていなければ、画像を `unreadable` として登録し、中身は何も保存しません。読んでいない画像が、表、索引、モデルに届くことはありません。
- **OCR の文章は、strict mode（厳格モード）で保護します。** OCR は、20 個のスキャンを、印刷された文章との類似度が中央値 0.99、最小 0.87 で読みました。そして、誤りは、ちょうど大事な値のところに出ます。ふつうのルールでは、壊れた値 13 個が、保存された文章に読めるまま残りました（"viraj.kohli87351 @mail.example"、余分な空白の入った IP、1 文字違うフィンガープリント）。どれも、元の値と同じではありませんでした。Strict mode のルールは、「迷ったら、取り除く」です。次のものを、印に置き換えます。
  - 文字と数字が混ざった単語
  - 8 桁以上の数字の並び
  - "@" のところに空白があるメールアドレス
  - 余分な空白やカンマの入った、点で区切った数字

  日付、金額、こちらのレコードの ID は残します。
- **モデルが「名前」としたものが改行をまたぐ場合は、無視します。** OCR の文章で、モデルが、行の終わりと次の行の始まりをつなげていたからです。
- **名前は、文章からだけでなく、案件から取ります。** Dispute の文書は、既知の名前の一覧を 2 つ足して保護します。
  - 同じ証拠のまとまりのどれかの文書で、ラベルのあとに見つかった名前
  - その dispute の口座の名義人。ingestion のプロセスが、clear zone の中で、vault から読み戻す（ingestion は、どのみち vault の鍵を持っている）

  "Customer Yashvi Contractor called" と書かれたサポートのメモは、ラベルがなく、モデルも名前だと見ませんでしたが、これで捕まります。
- **ポリシーは、名前のモデルに渡しません。** ポリシーは会社が書いたもので、顧客のデータは入っていません。モデルは、部署の名前を人だと見てしまいます。ポリシーの文章も、ルールによるステップは通ります。
- どの文書にも、文章をどうやって得たかを記録します（`direct`、`mime`、`pdf`、`ocr`、`unreadable`）。引用する人が、どこまで信用できるかを判断できるようにするためです。

## 測った結果（全データ、94 件の dispute の証拠のファイル 200 個）

| 証拠のファイルに書かれている機密の値 | 970 |
|---|---|
| Ingestion のあと、1 文字も違わずに読めるもの | 0 |
| 単語が 1 つでも読める名前 | 0 |
| 値との類似度が 0.75 以内のものが読める | 0 |

検査は `scripts/check_evidence_ingestion.py` で、件数は [docs/evidence/evidence-ingestion-check.json](../../evidence/evidence-ingestion-check.json) にあります。仕込んだ 410 個の値は、どの表にも 1 つも見つかりません。

## トレードオフ

- **このゼロが成り立つのは、このデータセットについてです。** スキャンは、本物と比べてきれいです（フォントは 1 つ、手書きも、スタンプもない）。また、スキャンした文書は、すべて、ラベルのあるフォームです。ラベルが読み誤られたスキャン（"Custorner:"）では、ラベルのルールが名前を見つけられません。そのときに残る網は、dispute の口座の名義人の名前だけです。OCR が名前も壊していれば、それも効きません。
- **Strict mode は、情報を失います。** 読み誤ったフィンガープリントは、トークンにせず、取り除きます。だから、OCR の文書を、その端末を通して結びつけることはできません。文字と数字が混ざった、害のない単語も取り除かれます。
- **名前のモデルは、今もマスクしすぎます。** ふつうの言葉を、名前と見ることがあります（あるメモでは、"Copy attached" が名前のトークンになった）。文章は安全なままですが、読みにくくなります。
- **口座の名義人を vault から読むということは、** ingestion が、前に保存した値を復号するということです。Ingestion は、clear zone の中で、すでに持っている鍵で復号し、その値を誰にも見せません。これは、マスク解除のポリシーが言う「unmask」ではなく、unmask として監査もしません。
- **Tesseract は、Python のパッケージではなく、システムのプログラムです。** CI と開発者の機械には入れてあります。アプリのイメージには、まだ入っていません。Ingestion は、ホストで動きます。Ingestion をコンテナにするなら、Tesseract が要ります。
- pdfplumber は、素の取り出しより、多くの仕事をします。220 個の文書の取り込みは、OCR と保護を含めて、合わせて約 12 秒です。pdfplumber だけの速さは、測っていません。

## コードの場所

- [src/riskcopilot/ingestion/documents.py](../../../src/riskcopilot/ingestion/documents.py): `pdf_text`（表を "ラベル: 値" に戻す）と、`image_text`（OCR）
- [src/riskcopilot/ingestion/readers.py](../../../src/riskcopilot/ingestion/readers.py): `EvidenceReader`: 1 件の dispute のファイルを、まとまりとして読む。`PolicyReader`
- [src/riskcopilot/protection/text.py](../../../src/riskcopilot/protection/text.py): `LEFTOVERS`: strict mode が OCR の文章から取り除くもの
- [src/riskcopilot/ingestion/runner.py](../../../src/riskcopilot/ingestion/runner.py): `_protect`: dispute の口座の名義人を、既知の名前として渡す
- [src/riskcopilot/db/migrations/0004_document_extraction.sql](../../../src/riskcopilot/db/migrations/0004_document_extraction.sql): 各文書の文章をどうやって得たか
- [scripts/check_evidence_ingestion.py](../../../scripts/check_evidence_ingestion.py): 完全に一致する残り、部分的な残り、近い残りの検査
- [docs/evidence/evidence-ingestion-check.json](../../evidence/evidence-ingestion-check.json): その結果
- [tests/ingestion/test_documents.py](../../../tests/ingestion/test_documents.py): 取り出した文章が、印刷された文章と一致する。壊れた値は取り除かれる
