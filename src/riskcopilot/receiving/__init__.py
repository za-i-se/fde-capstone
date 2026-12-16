"""Receiving a file somebody hands over: inspect it first, then take in what passed.

    inbox  ->  seen before?  ->  inspect (refuse the file, stop rows)  ->  bring into our shape
           ->  ingestion (tokens instead of sensitive values)  ->  stream / database

Nothing is taken in that the inspection did not let through, and nothing is taken in twice. The
parts that decide are the inspection (ADR 0037) and ingestion; this package only puts them in
order and writes down what happened to each file.

誰かが渡したファイルを受け取る: 先に確認し、通ったものだけを取り込む。

確認が通さなかったものは取り込まないし、同じものを二度は取り込まない。決めているのは、確認（ADR 0037）と
取り込み。このパッケージは、その順番を決め、ファイルごとに何が起きたかを書き残すだけ。
"""
