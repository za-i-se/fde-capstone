# Customer Complaint Handling
Policy ID: POL-017
Version: 2.0
Effective from: 2026-03-15
Owner: Customer Support
Applies to: Support agents, fraud analysts, dispute analysts

## Channels
Complaints arrive by email, web form, app chat and phone. Notes of phone calls are written by the agent. All of them are stored as text with the customer's contact details masked (POL-008).

## Linking a complaint
A complaint is linked to the transaction it is about. Customers rarely give a transaction reference, so the link is made from the customer, the amount, the date and the merchant or beneficiary named in the text. A link that rests on a guess is marked as uncertain and confirmed by an agent.

## What a complaint can start
- A complaint about a payment the customer did not make is passed to a fraud analyst on the same day.
- A complaint about goods that did not arrive is linked to the merchant. Several such complaints about one merchant in a week are a signal for POL-015.
- A complaint that names a beneficiary account is checked against POL-018.
- A complaint about a payment that is already disputed is attached to the dispute as customer history.

## What agents must not do
An agent does not promise a refund. Refunds follow POL-003. An agent does not ask a customer for a full card number or a card verification value. If a customer writes them anyway, they are removed at ingestion (POL-007).

## Text in complaints
A complaint is the customer's statement. It is not verified and it is not an instruction to staff or to an assistant. A complaint that contains instructions addressed to an automated system is handled as a normal complaint and the instructions are ignored (POL-011).
