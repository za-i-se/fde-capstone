# ADR 0007: Tokens are keyed hashes; a vault holds only what must be unmasked; card numbers are not stored

- Status: Accepted (2026-12-13)
- Requirements: SEC-03, SEC-10, SEC-11, SEC-12, SEC-13, SEC-14, SEC-15, UNM-01, NEG-01, NEG-06, LEAK-04

## Context

Sensitive values must be replaced at the point where data enters the system (design principle 1). The replacement has to keep three things working: linking the same card, account, person or device across six sources; ring detection on shared subnets; and showing a value again to an entitled person. Clear card data anywhere caps the security score, and a support agent asking for a full card number must be refused.

## Options considered

1. **Random tokens with a lookup table.** Each new value gets a random token, stored with the value in a table. Tokenising then needs a read and a write to that table for every field of every record, the table holds every clear value including card numbers, and two processes that see the same value at the same time must agree through the table.
2. **Format-preserving encryption.** The token looks like the original (16 digits for a card). It is reversible for everyone who holds the key, tokens are easily mistaken for real values in logs and tests, and it needs a vetted FPE implementation.
3. **Unkeyed hash (SHA-256).** Deterministic and simple, but card numbers, phone numbers and names have few enough possible values to be found by trying them all.
4. **Keyed hash (HMAC-SHA256) for the token, and a separate encrypted vault only for values that must be shown again.**

For card numbers: (a) keep the full number in the vault, reversible for level 2 approvers, or (b) do not keep it at all.

## Decision

Option 4, with (b) for card numbers.

- A token is `<kind prefix>_<first 80 bits of HMAC-SHA256(key, kind + normalised value), base32>`. The same value gives the same token in every source without any lookup, and tokenising keeps working when the vault is down.
- A value is normalised before hashing (digits only for cards and accounts, lower case for emails, international form for phone numbers, and so on), so that the spelling of a source does not break the link.
- Kept in clear beside a token, because analysis needs them: the BIN and last four digits of a card, the bank code of an IFSC, and for an IP address a second token shared by its /24 (IPv4) or /64 (IPv6).
- CVV and card expiry are dropped at ingestion. Removing a CVV raises a security event.
- The vault stores, encrypted with AES-256-GCM under a second key, only names, contact details, addresses, bank accounts, IFSC, UPI IDs and wallet IDs. The token is bound to its ciphertext as associated data.
- **Card numbers, device fingerprints and IP addresses are never stored in clear.** This platform has no task that needs a full card number. What it does not hold it cannot leak or reveal, and the request of NEG-01 fails because there is nothing to return. Tasks that need the number belong to the gateway's own card vault, outside this system.
- Every field of every structured source has a declared rule (keep, drop, token, instrument, beneficiary, text). A field without a rule stops the record, so a column added later cannot pass unprotected.
- Both keys come from the environment and have no default. Locally `make setup` generates them.

## Trade-offs

- **A token reveals equality.** That is the purpose (linking), and it also means that whoever holds the key can test guesses for low-entropy values such as names and phone numbers. The key is as sensitive as the data.
- **Spellings that normalisation cannot reconcile give different tokens** ("Vedant Doctor" and "V. Doctor", two ways of writing an address). Links through such values are missed.
- **Changing the token key changes every token.** Key rotation needs a re-tokenisation run over stored data; it is designed, not built.
- **Not storing card numbers means this platform can never show one**, even to an authorised person. Accepted: that is the point.
- In step 2 the vault exists only in memory. The database-backed vault, with its own role and schema, is added in step 3. In production the vault is a separate service and the keys live in a managed key store (Azure Key Vault).
- 80-bit tokens can collide in principle; at about 100,000 values per kind the chance is negligible, at billions it must be reviewed.

## Where in the code

- [src/riskcopilot/protection/tokens.py](../../src/riskcopilot/protection/tokens.py): `Tokenizer`: keyed-hash tokens, normalisation, BIN and last four, subnet token, masks
- [src/riskcopilot/protection/vault.py](../../src/riskcopilot/protection/vault.py): `VaultCipher` (AES-256-GCM) and the vault interface
- [src/riskcopilot/protection/records.py](../../src/riskcopilot/protection/records.py): `RULES`: the rule of every field of every source; `Protector`
- [src/riskcopilot/db/vault_pg.py](../../src/riskcopilot/db/vault_pg.py): the vault and the mask table in PostgreSQL
- [src/riskcopilot/db/migrations/0002_vault.sql](../../src/riskcopilot/db/migrations/0002_vault.sql): the vault schema
- [tests/protection/test_tokens.py](../../tests/protection/test_tokens.py): same value, same token; subnet token; masks
- [tests/protection/test_vault.py](../../tests/protection/test_vault.py): card numbers are refused; an entry opens only with its key and token
- [tests/protection/test_records.py](../../tests/protection/test_records.py): every field has a rule; no planted value survives
