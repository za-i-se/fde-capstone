# ADR 0012: Fraud score = rules plus a logistic regression kept as JSON; threshold from an agreed alert budget

- Status: Accepted (2026-12-13)
- Requirements: FRD-01, FRD-02, SCH-08, SCH-09, EVAL-02, NFR-02, NFR-07, NFR-19, MB-02

## Context

Every transaction needs a score with reason codes, computed in real time and never dependent on an LLM. The brief asks for recall of at least 80% "at the agreed alert budget" without giving the budget. Six kinds of fraud are in the data: the frauds of the PaySim base and five planted rings, one of which (card testing) happens only in the last thirty minutes.

## Options considered

**Model**

1. **Logistic regression.** The score is a sum of one term per feature, so each feature's share of a score is exact and can be shown as a reason. The model is a few dozen numbers.
2. **Gradient boosting.** Usually more accurate. Reasons need an approximation (SHAP), the model is a binary file, and scikit-learn must be installed where scoring runs.

**Rules**: with or without explicit rules for known patterns.

**Feature history**: in the worker's memory, or one database query per feature per event.

## Decision

- **Rules for known patterns, a logistic regression for the rest; the score is the larger of the two.** Four rules: the same amount again within 10 minutes, 20 declines in 30 minutes from one device or subnet (policy POL-014), a transfer to a new receiving account that 8 or more customers paid in 7 days, one device used by 4 or more customers in 7 days. A fired rule sets the score to at least 0.95.
- **The model is a JSON file** (`scoring/fraud_model.json`): feature names, means, scales, weights, intercept, thresholds, and where it came from. Scoring uses the standard library only. scikit-learn is a training dependency and is not in the application image.
- **Reason codes**: the rules that fired, then up to three model features with the largest positive share, and only features that are present in the transaction (value above average and a positive weight). A score always has at least one code; the database refuses an empty list.
- **Features are point-in-time.** `FeatureState` describes a transaction from the history before it, then adds it. Training passes the stored transactions through the same class, and the evaluation scores with the production code, so the reported numbers are what the worker produces. A test and a check on the full data confirm it (the stored scores give exactly the report's counts).
- **The history lives in the worker's memory** and is rebuilt from the database at start.
- **Split by time, 80/20.** The first 48,000 transactions train; the last 12,000 test. Labels are read from the generator's files by the training script only and never enter the database.
- **Assumption A-01: the analyst team can review 400 alerts a day** (agreed 2026-12-13; about 1.3 alerts per fraud in this dataset). The review threshold is the score that gives 400 alerts a day on the training part: **0.15**. The service alerts on the threshold; it has no cap on the number of alerts. Policy POL-013 states the same number; a test keeps them equal.
- **The model does not use "shared between customers" or burst features.** They are used by the rules and by correlation (step 5). See trade-offs.

## Measured on the test part (12,000 transactions, 2,098 frauds, never trained on)

| | Alerts | Recall | Precision |
|---|---|---|---|
| **Rules + logistic regression, threshold 0.15** | 2,725 | **0.916** (1,921 of 2,098) | **0.705** |
| Logistic regression alone, same number of alerts | 2,725 | 0.771 | 0.594 |
| Rules alone | 1,280 | 0.610 | 0.999 |
| Rules + gradient boosting, same number of alerts | 2,725 | 0.931 | 0.717 |

| Kind of fraud (test part) | Frauds | Alerted |
|---|---|---|
| PaySim base | 1,626 | 1,471 (0.905) |
| R2 card testing | 340 | 319 (0.938) |
| R4 merchant collusion | 131 | 131 (1.000) |

| Budget whose threshold was set on training | Recall on test | Precision on test |
|---|---|---|
| 200 a day | 0.764 | 0.956 |
| 300 a day | 0.870 | 0.860 |
| 400 a day (agreed) | 0.918 | 0.698 |
| 500 a day | 0.939 | 0.625 |

Computing one score takes 0.02 ms (P50) and 0.034 ms (P99) on a laptop, without the database. The full report is [docs/evidence/scoring-evaluation.json](../evidence/scoring-evaluation.json).

## Trade-offs

- **Gradient boosting catches 1.5 points more** at the same number of alerts (0.931 against 0.916). Exact reasons and a readable model were preferred.
- **The low-and-slow ring (R5) is not caught by scoring** (0 of 150 over the whole period). Its transactions look ordinary one by one; it is the target of correlation in step 5.
- **Card testing is caught by its rule only.** The training period holds no such attack, so the model alone finds almost none of it. This is the reason the rules exist.
- **The first evaluation run used sharing features in the model and alerted 48 of 173 legitimate shared-use transactions in the test part** (family devices, office networks). The feature set was then chosen on a validation split inside the training part (27% of such transactions alerted with the features, 11% without, for 0.6 points of recall) and the test part was measured again: 16 of 173. The test part was looked at twice, which is noted here.
- **Alert counts belong to this dataset.** Fraud is 15% of the transactions because the brief asks to keep every fraud row when sampling PaySim. The threshold gives 393 alerts a day on training and 447 on the test days, which include the card-testing burst (712 alerts on the busiest day). Grouping alerts into cases (step 5) is what makes such a day workable.
- **The planted patterns are clean**, and the second leg of a PaySim fraud pair is found by one rule (the same amount again); real data would give lower numbers.
- **One worker.** The feature history is in memory; several workers would need a shared store. Declined payments are loaded from the gateway log at start.

## Where in the code

- [src/riskcopilot/scoring/features.py](../../src/riskcopilot/scoring/features.py): `FeatureState`: point-in-time features (`features`, then `observe`)
- [src/riskcopilot/scoring/rules.py](../../src/riskcopilot/scoring/rules.py): the four rules and their thresholds
- [src/riskcopilot/scoring/model.py](../../src/riskcopilot/scoring/model.py): `LinearModel`: loads the JSON file, returns probability and exact contributions
- [src/riskcopilot/scoring/fraud_model.json](../../src/riskcopilot/scoring/fraud_model.json): the trained model and the review threshold
- [src/riskcopilot/scoring/scorer.py](../../src/riskcopilot/scoring/scorer.py): `Scorer.score`: score, band and reason codes
- [src/riskcopilot/scoring/history.py](../../src/riskcopilot/scoring/history.py): rebuilding the history at start; storing scores and alerts
- [src/riskcopilot/worker.py](../../src/riskcopilot/worker.py): `run`: scores each new transaction in the same savepoint that stores it
- [src/riskcopilot/db/migrations/0005_scores_and_alerts.sql](../../src/riskcopilot/db/migrations/0005_scores_and_alerts.sql): scores and alerts; an empty list of reasons is refused
- [training/fraud_model.py](../../training/fraud_model.py): training, the time split, the threshold and the evaluation
- [docs/evidence/scoring-evaluation.json](../../docs/evidence/scoring-evaluation.json): the evaluation report
- [tests/scoring/test_scoring.py](../../tests/scoring/test_scoring.py): features, rules, reason codes, no LLM code loaded
- [tests/scoring/test_worker_scoring.py](../../tests/scoring/test_worker_scoring.py): restart and replay give the same scores
- [tests/training/test_fraud_model.py](../../tests/training/test_fraud_model.py): the split, the threshold, recall as caught over all fraud
