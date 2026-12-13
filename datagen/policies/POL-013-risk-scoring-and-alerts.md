# Transaction Risk Scoring and Alert Thresholds
Policy ID: POL-013
Version: 3.1
Effective from: 2026-11-01
Owner: Risk Operations
Applies to: Fraud analysts, engineering

## Scoring
Every transaction receives a risk score between 0 and 1 when it is ingested. The score comes from rules and a statistical model. No language model takes part in scoring.

## Bands
- A score below {score_review}: no alert.
- A score from {score_review} up to {score_high}: an alert for review.
- A score of {score_high} or more: a high alert, shown first in the queue.
The thresholds are set so that the number of alerts per day stays within what the analyst team can review. They are changed only after an evaluation on labelled data.

## Reasons
Each score comes with the reasons behind it, for example a device not seen on the account before, a subnet shared with declined payments, or the same amount paid twice within minutes. An alert without reasons is not shown to an analyst.

## Declined payments
A declined payment is not a transaction and has no score. Declines are counted per device, subnet, card range and merchant, because bursts of declines are the main sign of card testing (POL-014).

## What a score is not
A score is not a decision. No card, account or merchant is blocked because of a score alone (POL-005).

## Evaluation
Precision and recall are measured on a labelled set before each release. Results for fraud that was planted in test data are reported separately from results on other fraud, so that nobody mistakes an easy test for a good model.
