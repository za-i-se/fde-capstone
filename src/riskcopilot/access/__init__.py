"""Access control: who may do what, checked in one place and written to the audit log.

    roles.py     the roles of policy POL-006 and what each may do
    control.py   the check itself: roles are read from the database at every call
    audit.py     the append-only audit log and the check of its hash chain
    users.py     granting and revoking roles; the demo users
    scoped.py    reading disputes, transactions and search results as a given person
    unmask.py    showing a clear value to an entitled person, through the database's gate
    notes.py     restricted investigation notes on a case

アクセス制御: 誰が何をしてよいかを1か所で確かめ、監査ログに書く。

    roles.py     ポリシー POL-006 の役割と、それぞれができること
    control.py   検査そのもの。役割は、呼ばれるたびにデータベースから読む
    audit.py     追記だけの監査ログと、そのハッシュの鎖の検証
    users.py     役割の付け外し。見本の利用者
    scoped.py    ある人として、異議・取引・検索結果を読む
    unmask.py    権限のある人に、平文の値を見せる。データベースの門を通る
    notes.py     ケースに付ける、制限つきの調査メモ
"""
