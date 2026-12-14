"""The copilot: a chat that answers from the records through tools, as the person who asks.

    guard.py    what is refused by code before any model is called (full card numbers)
    tools.py    the tools the model may call: all of them read, one prepares a draft proposal
    memory.py   conversations and their messages
    chat.py     one question: guard, the rounds of model and tools, the check of the answer

コパイロット: 尋ねた人として、道具を通して記録から答えるチャット。

    guard.py    モデルを呼ぶ前に、コードが断るもの（カード番号の全桁）
    tools.py    モデルが呼べる道具: どれも読むだけで、1つだけが提案の下書きを作る
    memory.py   会話と、そのメッセージ
    chat.py     質問1件: 関門、モデルと道具の往復、答えの確かめ
"""
