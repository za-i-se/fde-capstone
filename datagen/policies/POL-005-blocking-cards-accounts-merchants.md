# Blocking Cards, Accounts and Merchants
Policy ID: POL-005
Version: 1.4
Effective from: 2026-05-15
Owner: Risk Operations
Applies to: Fraud analysts, approvers

## Principle
No card, customer account or merchant is blocked without the approval of an authorised person. A risk score, an alert or a recommendation from an assistant is never enough on its own.

## Who approves
- Blocking a card or a customer account needs one level 1 approver.
- Blocking a merchant needs two approvers, one of them level 2.
- The requester cannot approve their own request.

## Before a block is requested
The analyst records the evidence that links the card, account or merchant to fraud, and checks for ordinary explanations. Many customers behind one office or campus network share an IP address. Members of one household share a device. Neither is evidence of fraud on its own.

## Temporary measures
While a request waits for approval, an analyst may ask the gateway for step-up authentication on the affected card or account. This does not need approval, because it does not stop a genuine customer from paying.

## Removing a block
A block is removed by the same approval path that created it. The removal is logged with its reason. A customer who was blocked in error is informed and the case is reviewed by the team lead.
