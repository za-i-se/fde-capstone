# Merchant Payout Hold
Policy ID: POL-004
Version: 2.0
Effective from: 2026-07-01
Owner: Risk Operations
Applies to: Fraud analysts, approvers, merchant support

## Purpose
A payout hold stops the settlement of a merchant's balance while a risk is investigated. It protects cardholders and the company, and it can seriously harm a merchant that has done nothing wrong. A hold is therefore always a privileged action.

## When a hold may be requested
- The merchant is part of a suspected fraud ring (POL-012).
- The merchant's refund rate or chargeback rate has crossed the review thresholds in POL-015 and the cause is not yet known.
- The merchant does not answer evidence requests on open disputes.
A sudden rise in refunds that comes from many unrelated customers is usually an operational problem, such as a failed delivery partner. It is a reason to contact the merchant first, not a reason to hold payouts.

## Approval
- Every hold needs an approver. The requester cannot approve their own request.
- A hold of up to {payout_hold_one_approver_max} for up to {payout_hold_one_approver_days} days needs one approver.
- A hold above {payout_hold_one_approver_max}, or longer than {payout_hold_one_approver_days} days, needs two approvers, one of them level 2.
- No hold lasts longer than {payout_hold_max_days} days without a new request.

## What a request contains
The request states the merchant, the amount held, the duration, the evidence, the expected impact on the merchant and its customers, and the rollback plan. The rollback of a hold is its release: the held amount is paid out with the next settlement.

## After approval
The hold is executed, the result is verified against the merchant's settlement status, and the case is updated. The merchant is told the reason and how to respond, unless telling them would harm a fraud investigation.
