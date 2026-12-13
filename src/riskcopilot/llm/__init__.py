"""The one way to a language model.

Every call to a model that generates text goes through `gateway.LlmGateway`. No other module
imports a provider's library. The gateway checks what is about to be sent, records the call,
and turns every kind of failure into one exception, so that callers have a single case to
handle: answer in degraded mode.

言語モデルへの、ただ1つの道。

文章を生成するモデルへの呼び出しは、すべて `gateway.LlmGateway` を通る。プロバイダーのライブラリを
import するモジュールは、ほかにない。窓口は、送ろうとしているものを検査し、呼び出しを記録し、
あらゆる失敗を1つの例外に変える。呼ぶ側が扱うのは、1つの場合だけになる: 劣化モードで答える。
"""
