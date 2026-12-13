-- Login: a password hash per user and server-side sessions.
--
-- A session is a row here. The browser holds a random value in a cookie; this table holds only
-- its SHA-256 hash, so a copy of the table does not let anyone log in. Ending the row ends the
-- session at once: on logout, when the user is deactivated, or when an administrator removes it.
-- What a logged-in person may do is still decided at every check from their roles (0010); a
-- session says who is asking and nothing more.
--
-- The application role (the API) reads password hashes in order to check a login. It can no
-- longer change a user's password or merchant: passwords are set by the owner role, from the
-- command line.
--
-- ログイン: 利用者ごとのパスワードのハッシュと、サーバー側のセッション。
--
-- セッションは、ここの1行。ブラウザは、Cookie にランダムな値を持つ。この表が持つのは、その SHA-256 の
-- ハッシュだけなので、表の写しを手に入れても、ログインはできない。行を終わらせれば、セッションはすぐ終わる:
-- ログアウトしたとき、利用者が無効にされたとき、管理者が消したとき。
-- ログインした人に何ができるかは、これまでどおり、検査のたびに役割から決まる（0010）。
-- セッションが示すのは、「誰が頼んでいるか」だけ。
--
-- アプリ用の役割（API）は、ログインを確かめるために、パスワードのハッシュを読む。利用者のパスワードや
-- 加盟店を変えることは、できなくなる: パスワードを設定するのは、持ち主の役割で、コマンドラインから。

ALTER TABLE users ADD COLUMN password_hash text;

CREATE TABLE sessions (
    session_hash text PRIMARY KEY,
    user_id      text NOT NULL REFERENCES users (user_id) ON DELETE CASCADE,
    created_at   timestamptz NOT NULL DEFAULT now(),
    last_seen_at timestamptz NOT NULL DEFAULT now(),
    expires_at   timestamptz NOT NULL,
    ended_at     timestamptz
);
CREATE INDEX sessions_user_idx ON sessions (user_id);

REVOKE UPDATE ON users FROM {app_role};
GRANT UPDATE (display_name, active) ON users TO {app_role};
GRANT SELECT, INSERT ON sessions TO {app_role};
GRANT UPDATE (last_seen_at, ended_at) ON sessions TO {app_role};
