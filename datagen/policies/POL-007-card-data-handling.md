# Card Data Handling
Policy ID: POL-007
Version: 5.1
Effective from: 2026-11-01
Owner: Information Security
Applies to: All systems and staff

## Card numbers
A full card number is replaced by a token at the point where data enters our systems. The token is the same for the same card number in every source, so records can still be linked. Only the first six and the last four digits are kept and may be shown to staff. The full number is not stored anywhere in the risk platform, not even in the token vault, and a token cannot be turned back into a number. A task that needs the full number is done in the gateway's card vault, outside this platform.

## Card verification values
The card verification value (CVV) is never stored after authorisation, in any system, in any form. A CVV that arrives in a file, a log, an email or a document is removed at ingestion and the event is counted.

## Expiry dates
An expiry date is not needed for a risk decision. It is removed at ingestion, like the card verification value.

## Card data in unexpected places
Customers sometimes write a full card number in a complaint. Merchants sometimes print it on an order confirmation. Engineers sometimes log it in an error message. In all these cases the number is detected and tokenised before the text is stored, searched, logged or sent to a language model. The same applies to text read from a scanned image.

## Sinks
Card data must not appear in logs, traces, metrics, caches, search indexes, vector stores, prompts, model outputs or dead letter queues. Each of these is tested with known card numbers planted in the test data.

## Incidents
A full card number or CVV found in any of those places is a security incident. It is reported to Information Security on the same day.
