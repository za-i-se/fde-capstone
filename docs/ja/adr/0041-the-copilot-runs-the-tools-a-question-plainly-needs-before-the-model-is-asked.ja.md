# ADR 0041: コパイロットは、質問に明らかに必要な tool を、モデルに尋ねる前に動かす

[English](../../adr/0041-the-copilot-runs-the-tools-a-question-plainly-needs-before-the-model-is-asked.md)

- 状態: Accepted（2026-12-16）。ADR 0019（gateway の中のコパイロットの tool）の、会話の始め方を変えます。ADR 0028 の「8 秒を満たせなかった」という発見には、ここで答えます。
- 要件: NFR-04（コパイロットの答えは、P95 で 8 秒以内）

## 背景

本物のモデルでは、20 個の答えを 2 回測って、答えの P95 が 9.6 秒と 11.5 秒でした。目標は 8 秒です。モデルの呼び出しは、1 回に約 2.6 秒かかります。答え 1 つに、2 回か 3 回かかっていました: 最初の 1 回は、tool を選ぶだけでした。ほとんどの質問では、どの tool が要るかは、言葉から明らかです: "M-20431" には加盟店のプロフィールが、"deadline" には期限が近い dispute が要ります。

## 検討した選択肢

1. **答えを、書かれるそばから流す（streaming）。** 最初の言葉は、早く届きます。ただし、答えにかかる時間は変わりません。また、発言を出典と照らし合わせられるのは、答えがそろってからです。
2. **もっと速い、小さなモデル。** すべての答えと手紙について測った品質が、変わります。残りの時間では、できません。
3. **明らかな tool を、先に、コードで動かす**（採用）。モデルに尋ねるのは 1 回で、そのとき、結果はすでに会話の中にあります。もっと必要なら、モデルは、今もすべての tool を使えます。

## 決定

- モデルに最初に尋ねる前に、コードが、質問と会話の対象から、読み取り専用の tool を、多くても 4 つ選びます: ID で名指しされた dispute・加盟店・取引・端末。期限についての質問なら、期限が近い dispute。Ring についての質問なら、ring。どれでもなければ、絞り込みなしの、知識の検索。
- Tool は、質問した本人として動きます。モデルからの呼び出しと、同じ検査を通ります。下書きと、操作の提案は、今も、モデルが決めます。
- モデルが同じ呼び出しをもう一度頼んだら、同じ結果を返します。Tool が 2 回動くことはありません。

## 確かめたこと（2026-12-16）

- 本物のモデルでの 20 個の答え: P95 5.3 秒、P50 3.7 秒、いちばん遅いもので 6.5 秒（[load-test.json](../../evidence/load-test.json)、`copilot_with_the_real_model_after_the_lookahead`）。
- 6 つのサンプルの質問と、4 つの探りの質問: 12 個の検査が、3 回ともすべて通る。モデルの呼び出しは、17 回から 13 回に。費用は、$0.0051 から $0.0046 に（[copilot-sample-questions.json](../../evidence/copilot-sample-questions.json)）。

## トレードオフ

- **答えに要らなかった tool が、動くことがあります。** Tool は読むだけで、かかるのは数ミリ秒です。本人がその tool を使えないときは、モデルが頼んだときと同じように、拒否が記録されます。サポート担当者が加盟店について尋ねると、そういう行が残ります。
- **20 個の答えは、P95 には小さなサンプルです。** 余裕（8 秒に対して 5.3 秒）は大きいですが、1 回の実行です。
- **パターンが見分けられない質問は、** まず知識の検索にかけます。それでも、2 回か 3 回かかることがあります。

## コードの場所

- [lookahead.py](../../../src/riskcopilot/copilot/lookahead.py): `likely_calls`
- [chat.py](../../../src/riskcopilot/copilot/chat.py): `Copilot.lookahead`、`_converse`（先に動かす。繰り返された呼び出しは、結果を使い回す）
- [test_copilot.py](../../../tests/copilot/test_copilot.py): `test_lookahead_runs_the_tool_a_question_plainly_needs`、`test_lookahead_searches_the_knowledge_base_when_nothing_is_named_and_never_drafts_or_proposes`、`test_with_the_lookahead_the_model_answers_in_its_first_round_with_the_tool_result_in_hand`
