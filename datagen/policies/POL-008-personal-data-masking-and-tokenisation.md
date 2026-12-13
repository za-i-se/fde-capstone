# Personal Data Masking and Tokenisation Standard
Policy ID: POL-008
Version: 3.3
Effective from: 2026-11-01
Owner: Data Protection Office
Applies to: All systems that store or process customer data

## What is protected
Names, email addresses, phone numbers, postal addresses, card numbers, UPI IDs, bank account numbers, wallet IDs, device fingerprints and IP addresses.

## How
- Structured fields are tokenised column by column at ingestion.
- Free text, such as complaints, emails, merchant evidence and log messages, is scanned for the same kinds of data, and every value found is replaced by its token.
- The same value always gets the same token, whichever source it came from. This keeps the link between a complaint and a transaction without showing the value.
- An IP address token keeps the information that two addresses are in the same subnet, because investigations depend on it.
- In the same way, family tokens keep the information that two device fingerprints start alike, that two email addresses differ only in a number, or that two phone numbers are consecutive. A family token cannot be turned back into a value and is never unmasked.

## Who sees what
Staff see masked values by default: a name as initials, a card as its last four digits, an email address as its first letter and its domain. A full value is shown only through the unmasking procedure in POL-009.

## Language models
Text sent to a language model contains tokens or masked values only. No model, internal or external, receives a clear card number, bank account number or contact detail.

## Testing
Known values are planted in the test data, and automated tests prove that none of them appears in clear in any store, log, trace, cache, index, prompt or response. A release is blocked when one of these tests fails.
