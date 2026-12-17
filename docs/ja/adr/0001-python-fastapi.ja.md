# ADR 0001: 試作の全体を、Python 3.12、FastAPI、Pydantic で作る

[English](../../adr/0001-python-fastapi.md)

- 状態: Accepted（2026-12-12）
- 要件: ING-11、API-01、FRD-01、RUB-22

## 背景

この試作には、古典的な ML のモデル、入力の検証をする HTTP の API、6 種類のソースの形式を読むファイルのパーサー、LLM の道具が要ります。1 人が 1 週間で作り、すべての部品を説明できなければなりません。

## 検討した選択肢

1. **Python + FastAPI + Pydantic。** ML（scikit-learn）も、パースも、API も、1 つの言語で書けます。Pydantic のモデルは、API の検証の層と、イベントや文書の共通のモデルを兼ねます。
2. **Node.js（Express か Fastify）。** API とコンソールには向きますが、古典的な ML には弱いです。モデルのために、2 つ目のランタイムが要ります。
3. **Go。** Scoring の経路の速さでは、いちばんです。ただし、ML と LLM のライブラリが少なく、1 週間で書くには時間がかかります。

## 決定

Python 3.12 と、FastAPI、Pydantic v2 にします。道具は、uv（依存、lock ファイル）、pytest、ruff（lint、整形、bandit のセキュリティのルール）です。

## トレードオフ

- Python は、本番の目標（10,000 TPS、scoring は P99 で 100 ms 未満）には向きません。本番の設計では、scoring の経路を切り離します。コパイロットに触れずに、scoring だけを増やしたり、書き直したりできるようにするためです（ADR 0002 と、拡張の戦略 LOAD-06 を参照）。
- uv は、pip より新しい道具です。lock ファイルのおかげで、CI でもイメージでも、同じものが入ります。慣れていないことを差し引いても、その価値があります。

## コードの場所

- [pyproject.toml](../../../pyproject.toml): Python の版、依存、pytest と ruff の設定
- [src/riskcopilot/api/main.py](../../../src/riskcopilot/api/main.py): FastAPI のアプリ
- [src/riskcopilot/models.py](../../../src/riskcopilot/models.py): ingestion、ストリーム、worker が共有する Pydantic のモデル
- [src/riskcopilot/config.py](../../../src/riskcopilot/config.py): 環境変数から読む設定（pydantic-settings）
- [tests/test_health.py](../../../tests/test_health.py): API のヘルスチェックのテスト
