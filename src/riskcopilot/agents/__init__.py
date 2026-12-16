"""Agent to agent (A2A): the fraud side and the dispute agent, two services that talk by the A2A protocol.

    fraud side (the API)                               dispute agent (a service of its own)
      a case is closed as fraud                          GET  /.well-known/agent-card.json  (signed)
      -> a row in the outbox, same transaction           POST /a2a  JSON-RPC "message/send"
      -> the sender reads the agent's card, checks          -> finds the open disputes of the case's
         its signature, sends a Task, keeps the result         transactions, records what it means
                                                               for each, answers with a Task

What travels is IDs and times, never personal data. Each side checks the other: the sender sends
only to a card signed by the dispute agent's key; the agent answers only a request with the shared
token, and believes a case is fraud only when the database says so. See ADR 0039.

エージェント同士（A2A）: 不正の側と dispute のエージェント。A2A のプロトコルで話す、2つのサービス。

運ぶのは ID と時刻だけで、個人データは運ばない。どちらの側も相手を確かめる: 送る係は、dispute の
エージェントの鍵で署名されたカードにだけ送る。エージェントは、共有の token を持つ依頼にだけ答え、
ケースが不正だと信じるのは、データベースがそう言うときだけ。ADR 0039 を参照。
"""
