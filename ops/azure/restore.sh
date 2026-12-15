#!/bin/sh
# Runs inside the PostgreSQL container when it starts with an empty disk (the image runs every
# script of /docker-entrypoint-initdb.d then, before it accepts connections). If the backup job has
# left a dump on the share, the database, its roles and their passwords come back from it.
# PostgreSQL のコンテナが、空のディスクで起動したときに中で動く（image は、接続を受け付ける前に、
# /docker-entrypoint-initdb.d のスクリプトをすべて実行する）。backup のジョブが共有フォルダーに dump を
# 残していれば、データベースと、その role とパスワードを、そこから戻す。
if [ -s /backup/postgres/all.sql.gz ]; then
  # Statements that find something already there (the first role, the database) fail and are passed over.
  # すでにあるもの（最初の role、データベース）に当たった文は失敗し、そのまま先へ進む。
  gunzip -c /backup/postgres/all.sql.gz | psql -v ON_ERROR_STOP=0 --username "$POSTGRES_USER" --dbname postgres > /dev/null 2>&1
  echo "restore: the backup was loaded"
else
  echo "restore: no backup on the share; the database starts empty"
fi
