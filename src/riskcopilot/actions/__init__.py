"""Privileged actions: payout holds, refunds, blocks and representment submissions.

    rules.py       the action types, who may propose which, the fixed rollback plans
    proposals.py   what a proposal says: evidence, expected impact, rollback plan (built by code)
    simulator.py   stands in for the payment systems outside
    workflow.py    propose -> approve or reject -> execute -> verify, and reversal

The rules of approval themselves are in the database (migration 0011), where no code path can go
around them.

特権操作: 支払いの保留、返金、ブロック、反論の提出。

    rules.py       操作の種類、誰がどれを提案できるか、決まった取り消し方
    proposals.py   提案に書くこと: 証拠、影響の見込み、取り消し方（コードが組み立てる）
    simulator.py   外の決済システムの代わり
    workflow.py    提案 → 承認か却下 → 実行 → 確認、そして取り消し

承認の決まりそのものは、データベース（migration 0011）にある。どのコードの経路も、そこを避けて通れない。
"""
