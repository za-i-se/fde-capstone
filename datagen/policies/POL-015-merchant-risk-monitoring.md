# Merchant Risk Monitoring
Policy ID: POL-015
Version: 2.4
Effective from: 2026-06-15
Owner: Risk Operations
Applies to: Fraud analysts, merchant support

## What is watched
For every merchant: the refund rate, the chargeback rate, the share of declined payments and the number of complaints.

## Review thresholds
- Refund rate: the rate of the last {refund_rate_window_days} days is at least {refund_rate_ratio} times the merchant's earlier rate, with at least {refund_rate_min_refunds} refunds in those days.
- Chargeback rate: more than {chargeback_rate_review_percent} percent of the merchant's transactions in a calendar month.
A merchant that crosses a threshold is reviewed. Crossing a threshold is a reason to look, not a finding.

## Finding the cause
The analyst separates three cases:
- Operational problem. Refunds come from many unrelated customers on their own devices, and complaints mention late or missing deliveries. The merchant is contacted and helped. No hold.
- Refund abuse. A few customers receive refunds again and again (POL-016).
- Fraud. Refunds, declines or chargebacks are tied to shared devices, subnets or card ranges (POL-012).

## Actions
A payout hold is requested only when the cause is fraud or the merchant does not respond (POL-004). For an operational problem, the merchant is asked for a recovery plan and the rate is watched every day until it returns to normal.

## Records
The review, its cause and the decision are recorded on the merchant's case, with the numbers that led to it.
