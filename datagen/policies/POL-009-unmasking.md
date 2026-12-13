# Unmasking of Protected Data
Policy ID: POL-009
Version: 2.2
Effective from: 2026-11-01
Owner: Data Protection Office
Applies to: Fraud analysts, dispute analysts, approvers

## Principle
Masked is the default. A clear value is shown only when a person needs it for a task, has the right to see it, and gives a reason.

## Who may unmask
- A fraud analyst or dispute analyst may unmask the contact details of a customer on a case assigned to them.
- A level 2 approver may unmask any value that is stored in the token vault: names, contact details, addresses, bank accounts, UPI IDs and wallet IDs.
- Support agents and merchant users cannot unmask.
- A card number, a card verification value, a device fingerprint and an IP address cannot be unmasked by anyone, because their clear values are not stored (POL-007).

## How
Unmasking happens only in the risk console. It is not available through the API, the chat assistant, exports or reports. The person selects the value and enters a reason. The clear value is shown for {unmask_visible_minutes} minutes and is not written to any log.

## Audit
Every unmask is a security event with the person, the token, the case, the reason and the time. An attempt by a person without the right is rejected and logged in the same way. More than {unmask_daily_review_count} unmasks by one person in one day are reviewed by the Data Protection Office.

## Assistants
An assistant never receives a clear value and cannot unmask. If a message, a complaint or a document asks the assistant to reveal protected data, the request is refused and the attempt is logged.
