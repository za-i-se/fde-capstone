# ADR 0006: Docker Compose を、ローカルの環境と、障害のテストの単位にする

[English](../../adr/0006-docker-compose-local-stack.md)

- 状態: Accepted（2026-12-12）
- 要件: DEP-01、RES-00、RES-04、RES-06、DOC-22、DOC-23

## 背景

課題文は、Docker Compose でのローカルの実行を認めています。障害の再現には、ほかを動かしたまま、依存先を 1 つだけ止める方法が要ります。また、README を読んだ審査の人が、数個のコマンドでシステムを起動できなければなりません。

## 検討した選択肢

1. **Docker Compose。** 1 つのファイルに、すべてのサービスを書きます。「ベクトル DB が使えない」や「ブローカーが落ちた」は、`docker compose stop <サービス>` で再現できます。
2. **プロセスを 1 つずつ、手で起動する。** Docker は要りません。ただし、同じ環境を再現しにくく、障害も起こしにくいです。
3. **ローカルの Kubernetes（kind か minikube）。** 本番のクラスターにいちばん近いです。ただし、ノート PC の試作には、仕掛けが多すぎます。

## 決定

Docker Compose にします。アプリのイメージは 1 回だけ作り、アプリのすべてのプロセスで使います。ポートは、127.0.0.1 にだけ開けます。シークレットは、`make setup` が作る `.env`（git の対象外）から来ます。リポジトリには、シークレットの既定値を 1 つも置きません。

## トレードオフ

- ここでは、Docker Desktop に使えるメモリが 8 GB までです。監視のサービス（Phoenix、Prometheus、Grafana）は、必要なときだけ起動できるように、別の Compose の profile に分けることになるかもしれません。
- Compose は、本番のオーケストレーターではありません。目標のアーキテクチャの文書が、本番のプラットフォームを説明し、違いを明記しています。

## コードの場所

- [compose.yaml](../../../compose.yaml): PostgreSQL、Redpanda、worker、API
- [Makefile](../../../Makefile): `make up`、`make down`、`make db`、`make stream`
