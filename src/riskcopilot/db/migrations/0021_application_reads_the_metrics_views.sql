-- The application reads the metrics views too, for the overview in the analyst console.
--
-- The risk numbers (alerts, false positive rate, case age, dispute win rate) are for the people
-- who do the work, and they are in the console, where roles decide who sees what. The console
-- counts them from the same views a dashboard reads, so that a number has one definition.
-- The application's role can read the tables behind these views already; this gives it nothing new to see.
--
-- アプリも、metrics の view を読む。アナリストのコンソールの Overview のため。
--
-- リスクの数字（alert、false positive rate、ケースの経過日数、dispute の勝率）は、仕事をする人のための
-- もので、コンソールに出す。誰が何を見られるかは、コンソールの役割が決める。コンソールは、ダッシュボードが
-- 読むのと同じ view から数える。数字の定義を、1つにするため。
-- アプリ用の役割は、この view の裏の表を、すでに読める。これで新しく見えるようになるものはない。

GRANT USAGE ON SCHEMA metrics TO {app_role};
GRANT SELECT ON ALL TABLES IN SCHEMA metrics TO {app_role};
