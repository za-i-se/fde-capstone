# Secrets and Credentials in Logs and Messages
Policy ID: POL-010
Version: 1.3
Effective from: 2026-02-01
Owner: Information Security
Applies to: Engineering, merchant support, all ingestion pipelines

## What counts as a secret
API keys, passwords, bearer tokens, session cookies, private keys and any other value that lets its holder act as a merchant, a customer or a system.

## Where secrets turn up
- Error messages that print a request with its authorisation header.
- Emails from merchants who paste a key or a password to show that it is correct.
- Stack traces and debug output copied into a support ticket.

## Rule
A secret is detected and removed at ingestion, before the text is stored, indexed, logged or sent to a language model. The secret is replaced by a marker that names its kind, for example a removed API key. The clear value is not kept anywhere, not even in the token vault: unlike a card number, nobody needs to see it again.

## What happens next
- The owner of the secret is told that it was exposed and must replace it. For a merchant key, merchant support contacts the merchant on the same day.
- The event is counted and reported to Information Security every week.
- The pipeline that received the secret is not stopped. One bad line must not block the rest of a file.

## Our own secrets
Our systems read their secrets from the secret store of the platform. No secret is written in source code, in a container image, in a configuration file under version control or in a log line.
