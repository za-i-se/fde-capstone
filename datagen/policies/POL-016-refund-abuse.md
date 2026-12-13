# Refund Abuse
Policy ID: POL-016
Version: 1.1
Effective from: 2026-05-01
Owner: Risk Operations
Applies to: Fraud analysts, dispute analysts

## What refund abuse is
A customer buys, receives the goods and claims a refund without returning them, and does so repeatedly. It differs from fraud with stolen cards: the customer is genuine and uses their own account and device.

## How it is recognised
A customer is reviewed when they receive {refund_abuse_refunds} or more refunds from the same merchant within {refund_abuse_days} days. Other signs are refunds requested soon after each purchase and the same reason given each time.

## What it is not
A merchant with a delivery problem produces many refunds, each to a different customer. That is an operational problem (POL-015) and none of those customers is abusing refunds.

## Handling
- The analyst checks the merchant's evidence for each refunded order: delivery proof and the notes of the merchant's support team.
- The merchant is told about the pattern and may ask for returns before refunding this customer.
- Further refunds to the customer above {refund_no_approval_max} follow the approval limits of POL-003, like any other refund.
- An account is blocked only through POL-005, with evidence, and never by an automated rule.

## Disputes
When such a customer raises a chargeback instead of asking for a refund, the earlier refunds are part of the customer history in the representment (POL-001).
