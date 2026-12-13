# Card Testing Response Playbook
Policy ID: POL-014
Version: 1.5
Effective from: 2026-05-01
Owner: Risk Operations
Applies to: Fraud analysts, on-call engineers

## What card testing is
Fraudsters who hold stolen card numbers try small payments at many merchants to find the cards that still work. Most attempts are declined. The pattern is fast, automated and short: often less than an hour.

## How it is recognised
An alert is raised when {card_testing_declines} or more payments are declined within {card_testing_window_minutes} minutes from one device, one subnet or one card range. Typical signs are many cards from neighbouring card ranges, a small number of devices, small amounts and several merchants at once.

## First steps
- Consolidate the alerts into one case (POL-012).
- List the devices, subnets, card ranges and merchants involved.
- Ask the gateway to require step-up authentication for the card ranges and devices in the case. This needs no approval.

## Further steps that need approval
- Blocking the cards that were authorised during the burst (POL-005).
- A payout hold on a merchant, only when the merchant itself appears to be part of the attack (POL-004). A merchant that was merely used for testing is a victim and is informed, not held.

## Afterwards
The issuers of the affected card ranges are informed through the card networks. Authorised payments from the burst are watched for chargebacks, which usually arrive within a few weeks with a fraud reason code.
