# Refund Approval Authority
Policy ID: POL-003
Version: 4.1
Effective from: 2026-07-01
Owner: Risk Operations
Applies to: Dispute analysts, fraud analysts, approvers

## Purpose
Refunds move money out of a merchant's settlement balance. This policy sets who may issue a refund and when a second or third person must agree.

## Limits
- A refund of up to {refund_no_approval_max} may be issued by a dispute analyst without approval.
- A refund above {refund_no_approval_max} and up to {refund_one_approver_max} needs one approver, level 1 or level 2.
- A refund above {refund_one_approver_max} needs two approvers, and at least one of them must be a level 2 approver.
- Several refunds to the same customer for the same order are added together before the limit is applied.

## Rules that always apply
- The person who requests a refund can never approve it, whatever their role.
- A refund can only be issued against a settled purchase, and the total refunded can never be more than the amount of the purchase.
- A request names the transaction, the amount, the reason, the evidence, the expected effect on the customer and the merchant, and how the refund would be reversed if it turns out to be wrong.
- An assistant or automated tool may propose a refund. It may not approve or execute one.

## Reversal
A refund issued in error is reversed by a new debit to the customer only with the customer's consent, or otherwise recovered from the merchant under the merchant agreement. The reversal is a privileged action of its own and follows the same limits.

## Records
Every request, approval, rejection, execution and reversal is written to the audit log (POL-019).
