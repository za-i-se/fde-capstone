"""Dataset generator: public base data plus synthetic enrichment.

This package is not part of the application. It writes RAW data, as it would arrive
at the payment gateway: card numbers, CVVs, names, phone numbers and IP addresses are
in clear text. Tokenisation is the application's job at ingestion, not the generator's.

Ground-truth labels are written to a separate `labels/` folder that the application
never ingests; they are for evaluation only.

データセットの生成器: 公開データを土台に、合成データで肉付けする。

このパッケージはアプリの一部ではない。決済ゲートウェイに届くままの「生」のデータを書く。
カード番号、CVV、氏名、電話番号、IP アドレスは平文のまま。
トークン化は取り込み時にアプリが行う仕事で、生成器の仕事ではない。

正解ラベルは別の `labels/` フォルダに書く。アプリは取り込まず、評価だけに使う。
"""
