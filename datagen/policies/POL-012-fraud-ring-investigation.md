# Fraud Ring Investigation and Case Consolidation
Policy ID: POL-012
Version: 3.0
Effective from: 2026-11-01
Owner: Risk Operations
Applies to: Fraud analysts

## Purpose
One group of fraudsters can cause hundreds of alerts at many merchants. Working each alert as a separate case wastes time and hides the pattern. Related alerts are therefore consolidated into one case.

## Cases
Every alert belongs to a case. The alerts of one customer are kept in one open case, however many transactions raised them.

## What links customers into a ring
Sharing as such is ordinary. Only links that ordinary customers do not produce are used:
- One device used by {ring_shared_device_customers} or more customers within {ring_shared_device_days} days.
- One receiving account that {ring_mule_senders} or more customers sent transfers to within {ring_mule_days} days.
- {card_testing_declines} or more declined payments from one subnet within {card_testing_window_minutes} minutes (POL-014).
- {ring_contact_family_customers} or more customers registered with look-alike email addresses or consecutive phone numbers.
- {ring_device_family_devices} or more devices whose fingerprints start alike.

Look-alike values are compared through family tokens (POL-008). No clear email address, phone number or device fingerprint is needed, or used, for linking.

## When a ring is reported
Customers who share such a link are joined, and groups that touch are merged. A group of {ring_min_customers} or more customers is reported as a ring, whether or not its transactions raised alerts. The report names the number of customers, merchants and transactions, the time span, and the evidence for each link.

## Ordinary explanations
- An office, a campus or a mobile carrier puts many unrelated customers behind one IP address.
- Two members of a household use one phone.
- A popular merchant or receiving account has many customers.
None of these, on its own, links customers into a ring: a shared subnet, a device used by two or three people and an account with a few senders stay below the thresholds above.

## Actions
A consolidated case may lead to requests for blocks (POL-005) or payout holds (POL-004). Each request names the case and its evidence. Customers who complain about a payment in the case are linked to it (POL-017).

## Closing a ring
The analyst records whether the ring was confirmed or dismissed as a false positive. This decision is used to review the linking rules.
