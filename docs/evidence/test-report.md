# Test report

Written by `make test-report` on 2026-12-17 06:17 UTC, on commit `3ae20bb`. The three gates were run one after the other on one machine, with the commands the pipeline uses ([ci.yml](../../.github/workflows/ci.yml)). Which test belongs to which gate is decided in [tests/conftest.py](../../tests/conftest.py).

| Gate | Tests | Passed | Failed | Errors | Skipped | Seconds |
|---|---|---|---|---|---|---|
| Functional gate | 476 | 476 | 0 | 0 | 0 | 437 |
| Security gate | 340 | 340 | 0 | 0 | 0 | 239 |
| Quality gate | 20 | 20 | 0 | 0 | 0 | 61 |
| **All** | **836** | **836** | **0** | **0** | **0** | **737** |

## Functional gate

| Test file | Tests | Passed | Failed | Errors | Skipped |
|---|---|---|---|---|---|
| [tests/actions/test_actions.py](../../tests/actions/test_actions.py) | 38 | 38 | 0 | 0 | 0 |
| [tests/api/test_api.py](../../tests/api/test_api.py) | 39 | 39 | 0 | 0 | 0 |
| [tests/api/test_services.py](../../tests/api/test_services.py) | 6 | 6 | 0 | 0 | 0 |
| [tests/copilot/test_copilot.py](../../tests/copilot/test_copilot.py) | 40 | 40 | 0 | 0 | 0 |
| [tests/correlation/test_cases.py](../../tests/correlation/test_cases.py) | 11 | 11 | 0 | 0 | 0 |
| [tests/correlation/test_rings.py](../../tests/correlation/test_rings.py) | 15 | 15 | 0 | 0 | 0 |
| [tests/datagen/test_build.py](../../tests/datagen/test_build.py) | 12 | 12 | 0 | 0 | 0 |
| [tests/datagen/test_complaints.py](../../tests/datagen/test_complaints.py) | 10 | 10 | 0 | 0 | 0 |
| [tests/datagen/test_disputes_and_logs.py](../../tests/datagen/test_disputes_and_logs.py) | 10 | 10 | 0 | 0 | 0 |
| [tests/datagen/test_evidence_and_policies.py](../../tests/datagen/test_evidence_and_policies.py) | 14 | 14 | 0 | 0 | 0 |
| [tests/db/test_database.py](../../tests/db/test_database.py) | 10 | 10 | 0 | 0 | 0 |
| [tests/db/test_lent.py](../../tests/db/test_lent.py) | 2 | 2 | 0 | 0 | 0 |
| [tests/disputes/test_citations.py](../../tests/disputes/test_citations.py) | 4 | 4 | 0 | 0 | 0 |
| [tests/disputes/test_disputes.py](../../tests/disputes/test_disputes.py) | 14 | 14 | 0 | 0 | 0 |
| [tests/disputes/test_drafting.py](../../tests/disputes/test_drafting.py) | 10 | 10 | 0 | 0 | 0 |
| [tests/ingestion/test_documents.py](../../tests/ingestion/test_documents.py) | 16 | 16 | 0 | 0 | 0 |
| [tests/ingestion/test_ingestion.py](../../tests/ingestion/test_ingestion.py) | 7 | 7 | 0 | 0 | 0 |
| [tests/ingestion/test_parts.py](../../tests/ingestion/test_parts.py) | 7 | 7 | 0 | 0 | 0 |
| [tests/ingestion/test_transactions.py](../../tests/ingestion/test_transactions.py) | 12 | 12 | 0 | 0 | 0 |
| [tests/inspection/test_inspection.py](../../tests/inspection/test_inspection.py) | 10 | 10 | 0 | 0 | 0 |
| [tests/llm/test_client.py](../../tests/llm/test_client.py) | 4 | 4 | 0 | 0 | 0 |
| [tests/llm/test_gateway.py](../../tests/llm/test_gateway.py) | 8 | 8 | 0 | 0 | 0 |
| [tests/monitoring/test_drift.py](../../tests/monitoring/test_drift.py) | 6 | 6 | 0 | 0 | 0 |
| [tests/monitoring/test_merchants.py](../../tests/monitoring/test_merchants.py) | 2 | 2 | 0 | 0 | 0 |
| [tests/monitoring/test_metrics.py](../../tests/monitoring/test_metrics.py) | 11 | 11 | 0 | 0 | 0 |
| [tests/monitoring/test_releases.py](../../tests/monitoring/test_releases.py) | 5 | 5 | 0 | 0 | 0 |
| [tests/receiving/test_receiving.py](../../tests/receiving/test_receiving.py) | 10 | 10 | 0 | 0 | 0 |
| [tests/release/test_manifest.py](../../tests/release/test_manifest.py) | 7 | 7 | 0 | 0 | 0 |
| [tests/retrieval/test_chunking.py](../../tests/retrieval/test_chunking.py) | 11 | 11 | 0 | 0 | 0 |
| [tests/retrieval/test_comparison.py](../../tests/retrieval/test_comparison.py) | 4 | 4 | 0 | 0 | 0 |
| [tests/retrieval/test_search.py](../../tests/retrieval/test_search.py) | 28 | 28 | 0 | 0 | 0 |
| [tests/scoring/test_scoring.py](../../tests/scoring/test_scoring.py) | 16 | 16 | 0 | 0 | 0 |
| [tests/scoring/test_worker_idle.py](../../tests/scoring/test_worker_idle.py) | 3 | 3 | 0 | 0 | 0 |
| [tests/scoring/test_worker_scoring.py](../../tests/scoring/test_worker_scoring.py) | 7 | 7 | 0 | 0 | 0 |
| [tests/stream/test_stream.py](../../tests/stream/test_stream.py) | 4 | 4 | 0 | 0 | 0 |
| [tests/test_attack_pack.py](../../tests/test_attack_pack.py) | 3 | 3 | 0 | 0 | 0 |
| [tests/test_azure_scripts.py](../../tests/test_azure_scripts.py) | 4 | 4 | 0 | 0 | 0 |
| [tests/test_ci_scope.py](../../tests/test_ci_scope.py) | 26 | 26 | 0 | 0 | 0 |
| [tests/test_demo.py](../../tests/test_demo.py) | 3 | 3 | 0 | 0 | 0 |
| [tests/test_evidence_charts.py](../../tests/test_evidence_charts.py) | 4 | 4 | 0 | 0 | 0 |
| [tests/test_health.py](../../tests/test_health.py) | 2 | 2 | 0 | 0 | 0 |
| [tests/test_load_test.py](../../tests/test_load_test.py) | 5 | 5 | 0 | 0 | 0 |
| [tests/test_make_env.py](../../tests/test_make_env.py) | 3 | 3 | 0 | 0 | 0 |
| [tests/test_release_drill.py](../../tests/test_release_drill.py) | 3 | 3 | 0 | 0 | 0 |
| [tests/test_requirements_matrix.py](../../tests/test_requirements_matrix.py) | 1 | 1 | 0 | 0 | 0 |
| [tests/test_seed_demo.py](../../tests/test_seed_demo.py) | 2 | 2 | 0 | 0 | 0 |
| [tests/test_seed_scan.py](../../tests/test_seed_scan.py) | 4 | 4 | 0 | 0 | 0 |
| [tests/test_test_report.py](../../tests/test_test_report.py) | 3 | 3 | 0 | 0 | 0 |

## Security gate

| Test file | Tests | Passed | Failed | Errors | Skipped |
|---|---|---|---|---|---|
| [tests/access/test_a2a.py](../../tests/access/test_a2a.py) | 7 | 7 | 0 | 0 | 0 |
| [tests/access/test_access.py](../../tests/access/test_access.py) | 31 | 31 | 0 | 0 | 0 |
| [tests/access/test_case_files.py](../../tests/access/test_case_files.py) | 3 | 3 | 0 | 0 | 0 |
| [tests/access/test_dispute_steps.py](../../tests/access/test_dispute_steps.py) | 7 | 7 | 0 | 0 | 0 |
| [tests/access/test_source_files.py](../../tests/access/test_source_files.py) | 13 | 13 | 0 | 0 | 0 |
| [tests/access/test_uploads.py](../../tests/access/test_uploads.py) | 9 | 9 | 0 | 0 | 0 |
| [tests/actions/test_actions.py](../../tests/actions/test_actions.py) | 6 | 6 | 0 | 0 | 0 |
| [tests/api/test_api.py](../../tests/api/test_api.py) | 10 | 10 | 0 | 0 | 0 |
| [tests/api/test_tracing_api.py](../../tests/api/test_tracing_api.py) | 3 | 3 | 0 | 0 | 0 |
| [tests/console/test_console.py](../../tests/console/test_console.py) | 10 | 10 | 0 | 0 | 0 |
| [tests/copilot/test_copilot.py](../../tests/copilot/test_copilot.py) | 8 | 8 | 0 | 0 | 0 |
| [tests/correlation/test_cases.py](../../tests/correlation/test_cases.py) | 1 | 1 | 0 | 0 | 0 |
| [tests/correlation/test_rings.py](../../tests/correlation/test_rings.py) | 2 | 2 | 0 | 0 | 0 |
| [tests/datagen/test_build.py](../../tests/datagen/test_build.py) | 1 | 1 | 0 | 0 | 0 |
| [tests/datagen/test_complaints.py](../../tests/datagen/test_complaints.py) | 1 | 1 | 0 | 0 | 0 |
| [tests/datagen/test_disputes_and_logs.py](../../tests/datagen/test_disputes_and_logs.py) | 1 | 1 | 0 | 0 | 0 |
| [tests/datagen/test_evidence_and_policies.py](../../tests/datagen/test_evidence_and_policies.py) | 1 | 1 | 0 | 0 | 0 |
| [tests/db/test_database.py](../../tests/db/test_database.py) | 1 | 1 | 0 | 0 | 0 |
| [tests/disputes/test_citations.py](../../tests/disputes/test_citations.py) | 2 | 2 | 0 | 0 | 0 |
| [tests/disputes/test_disputes.py](../../tests/disputes/test_disputes.py) | 1 | 1 | 0 | 0 | 0 |
| [tests/disputes/test_drafting.py](../../tests/disputes/test_drafting.py) | 1 | 1 | 0 | 0 | 0 |
| [tests/ingestion/test_ingestion.py](../../tests/ingestion/test_ingestion.py) | 2 | 2 | 0 | 0 | 0 |
| [tests/ingestion/test_parts.py](../../tests/ingestion/test_parts.py) | 5 | 5 | 0 | 0 | 0 |
| [tests/ingestion/test_transactions.py](../../tests/ingestion/test_transactions.py) | 1 | 1 | 0 | 0 | 0 |
| [tests/inspection/test_inspection.py](../../tests/inspection/test_inspection.py) | 20 | 20 | 0 | 0 | 0 |
| [tests/llm/test_gateway.py](../../tests/llm/test_gateway.py) | 4 | 4 | 0 | 0 | 0 |
| [tests/llm/test_untrusted.py](../../tests/llm/test_untrusted.py) | 33 | 33 | 0 | 0 | 0 |
| [tests/monitoring/test_merchants.py](../../tests/monitoring/test_merchants.py) | 1 | 1 | 0 | 0 | 0 |
| [tests/monitoring/test_metrics.py](../../tests/monitoring/test_metrics.py) | 3 | 3 | 0 | 0 | 0 |
| [tests/protection/test_presidio_detector.py](../../tests/protection/test_presidio_detector.py) | 5 | 5 | 0 | 0 | 0 |
| [tests/protection/test_records.py](../../tests/protection/test_records.py) | 16 | 16 | 0 | 0 | 0 |
| [tests/protection/test_text.py](../../tests/protection/test_text.py) | 62 | 62 | 0 | 0 | 0 |
| [tests/protection/test_tokens.py](../../tests/protection/test_tokens.py) | 31 | 31 | 0 | 0 | 0 |
| [tests/protection/test_vault.py](../../tests/protection/test_vault.py) | 10 | 10 | 0 | 0 | 0 |
| [tests/receiving/test_receiving.py](../../tests/receiving/test_receiving.py) | 4 | 4 | 0 | 0 | 0 |
| [tests/retrieval/test_search.py](../../tests/retrieval/test_search.py) | 5 | 5 | 0 | 0 | 0 |
| [tests/scoring/test_scoring.py](../../tests/scoring/test_scoring.py) | 4 | 4 | 0 | 0 | 0 |
| [tests/scoring/test_worker_scoring.py](../../tests/scoring/test_worker_scoring.py) | 1 | 1 | 0 | 0 | 0 |
| [tests/test_attack_pack.py](../../tests/test_attack_pack.py) | 1 | 1 | 0 | 0 | 0 |
| [tests/test_log_safety.py](../../tests/test_log_safety.py) | 4 | 4 | 0 | 0 | 0 |
| [tests/test_seed_scan.py](../../tests/test_seed_scan.py) | 1 | 1 | 0 | 0 | 0 |
| [tests/test_tracing.py](../../tests/test_tracing.py) | 8 | 8 | 0 | 0 | 0 |

## Quality gate

| Test file | Tests | Passed | Failed | Errors | Skipped |
|---|---|---|---|---|---|
| [tests/quality/test_quality_gate.py](../../tests/quality/test_quality_gate.py) | 6 | 6 | 0 | 0 | 0 |
| [tests/training/test_draft_judge.py](../../tests/training/test_draft_judge.py) | 6 | 6 | 0 | 0 | 0 |
| [tests/training/test_fraud_model.py](../../tests/training/test_fraud_model.py) | 8 | 8 | 0 | 0 | 0 |
