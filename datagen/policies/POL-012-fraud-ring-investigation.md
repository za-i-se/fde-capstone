# Fraud Ring Investigation and Case Consolidation
Policy ID: POL-012
Version: 2.3
Effective from: 2026-06-01
Owner: Risk Operations
Applies to: Fraud analysts

## Purpose
One group of fraudsters can cause hundreds of alerts at many merchants. Working each alert as a separate case wastes time and hides the pattern. Related alerts are therefore consolidated into one case.

## What links alerts
- The same device fingerprint used by different customers.
- IP addresses in the same subnet used by different customers within a short time.
- Card numbers from the same or neighbouring card ranges.
- Payments or transfers to the same beneficiary account.
- The same merchant receiving many small payments that are declined or refunded.

## When a ring is reported
A ring is reported when at least {ring_min_alerts} alerts share one of these entities within {ring_window_hours} hours and no ordinary explanation fits. The case names the accounts and merchants involved and the evidence for each link.

## Ordinary explanations
- An office, a campus or a mobile carrier puts many unrelated customers behind one IP address.
- Two members of a household use one phone.
- A popular merchant has many customers from one city.
Sharing one entity for an ordinary reason is not a ring. A case must show more than one kind of link, or one link together with fraud signals on the transactions themselves.

## Actions
A consolidated case may lead to requests for blocks (POL-005) or payout holds (POL-004). Each request names the case and its evidence. Customers who complain about a payment in the case are linked to it (POL-017).

## Closing a case
The analyst records whether the ring was confirmed, partly confirmed or a false positive. This decision is used to review the linking rules.
