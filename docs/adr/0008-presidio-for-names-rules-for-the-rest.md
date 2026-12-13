# ADR 0008: Free text is protected by rules first; Microsoft Presidio finds names; replacement is our own

- Status: Accepted (2026-12-13)
- Requirements: SEC-13, SEC-14, SEC-16, SEC-17, SEC-18, LEAK-01 to LEAK-05, EVAL-06

## Context

Complaints, emails, merchant evidence, OCR output and log messages hold sensitive values anywhere in running text. They must be replaced before the text is stored, indexed or sent to a model, and a value must get the same token as the same value in a structured field (ADR 0007). The instructor recommended Microsoft Presidio. What it can do in its current version (2.2.366, MIT licence) was checked against its documentation and by running it on the generated dataset.

## Options considered

1. **Presidio Analyzer and Anonymizer with their defaults.** The Anonymizer replaces a name by `<PERSON>`. Every name becomes the same marker, so the link between a complaint and a transaction is lost. It has a `custom` operator that calls a function per finding, but then the Anonymizer adds nothing over handling the Analyzer's findings ourselves.
2. **Presidio Analyzer for everything, our own replacement.** Tried. Its email recogniser checks the top-level domain against a public list, so it found none of the dataset's addresses (`@mail.example` is a reserved domain). It has no recogniser for UPI IDs, IFSC, Indian account numbers, wallet IDs, device fingerprints, postal addresses or API keys. Its default setup loads about seventy recognisers for other countries and downloads a 400 MB language model by itself.
3. **Rules only, no model.** Deterministic and fast, but two words are a name only to something that has learnt what names look like.
4. **Rules for everything with a recognisable shape; Presidio only for what needs a model (names, and phone numbers in unusual spellings); our own replacement.**

## Decision

Option 4. A text passes six steps (`protection/text.py`); where two findings overlap, the earlier step wins:

1. secrets (API keys, bearer tokens, passwords, private keys): removed, not stored, a security event is raised;
2. card data: card numbers that pass the Luhn check become PAN tokens; CVV and expiry next to their label are removed;
3. known values: the values of the same record's structured fields (a complaint's sender) wherever they are written in the text;
4. patterns: email, UPI ID, phone, IP address, IFSC, bank account, wallet ID, device fingerprint, Indian postal address, and a name that follows a label such as "Customer:";
5. Presidio's Analyzer with two recognisers only: spaCy NER for PERSON, and its phone recogniser for India;
6. repeats: a name found by step 4 or 5 is replaced wherever else the text writes it.

Only `protection/presidio_detector.py` imports Presidio and spaCy. Importing the protection package does not load them (tested), so the scoring worker can make tokens without a language model. The Anonymizer package is not installed.

**Language model: `en_core_web_sm` (12.8 MB).** Measured against `en_core_web_lg` (400.7 MB) on all 22,426 free texts of the generated dataset:

| Names still readable after protection | `sm` | `lg` |
|---|---|---|
| Complaint sender names, model only, without step 3 | 2,296 of 10,000 | 2,830 of 10,000 |
| Complaint sender names, all steps | 0 of 10,000 | 0 of 10,000 |
| Customer names in evidence, model only, before the label and repeat rules existed | 67 of 188 | 39 of 188 |
| Customer names in evidence, all steps | 16 of 188 | 15 of 188 |

The large model was better only where the rules did nothing. With the rules in place the difference is one name in 188, for thirty times the size. The large model was removed.

## Measured result (all steps, `en_core_web_sm`)

Of 28,956 sensitive values known to be written in the texts, 16 could still be read after protection, all of them customer names in merchant support notes ("Customer Vedant Doctor called ..."), which have no labelled field and where the model did not see a name. Every email address, phone number, card number, account, UPI ID, wallet ID, device fingerprint, IP address, postal address and planted secret was replaced. The counts are in [docs/evidence/text-protection-leak-rate.json](../evidence/text-protection-leak-rate.json); the script is `scripts/measure_text_protection.py`.

## Trade-offs

- **The leak rate of names in evidence is 8.5% (16 of 188), not zero.** It is reported, not hidden. Two further defences are planned: at ingestion (step 3), a name found in one document of a dispute's evidence pack is passed as a known value to the other documents of the pack; at the LLM gateway (step 6), text is checked once more before it is sent.
- **The numbers are optimistic.** The patterns were written while looking at this dataset: its addresses come from one generator and its secrets from a few templates. Real text will have shapes these patterns miss. A name written differently from the record ("V. Doctor"), or only a first name, is not found by step 3.
- **Over-masking.** In a sample of 1,500 complaints the model reported about 5,200 names; about 1,050 were the sender and about 2,500 were redaction marks ("XXXX XXXX"), which are now skipped. Most of the rest were company and product names ("Cash App", "Venmo"). They become name tokens and are stored in the vault as if they were names. The text stays safe but reads worse, and the vault holds entries that are not personal data.
- **Presidio and spaCy are heavy dependencies** (the whole virtual environment is about 260 MB with the small model) for what is, in this design, one NER call. They are kept because the model is what finds names, and because Presidio is the tool the client's team knows.
- **Speed:** about 11 ms per text on a laptop (170 s for 15,707 distinct texts). Fine for batch ingestion; too slow for the scoring path, which does not use it.
- A name found by the model is trusted for the whole text (step 6). A wrong finding is therefore repeated.

## Where in the code

- [src/riskcopilot/protection/text.py](../../src/riskcopilot/protection/text.py): `TextProtector`: the steps of free-text protection
- [src/riskcopilot/protection/presidio_detector.py](../../src/riskcopilot/protection/presidio_detector.py): the only module that imports Presidio and spaCy
- [scripts/measure_text_protection.py](../../scripts/measure_text_protection.py): the leak-rate measurement
- [docs/evidence/text-protection-leak-rate.json](../../docs/evidence/text-protection-leak-rate.json): its result
- [tests/protection/test_text.py](../../tests/protection/test_text.py): each step, and the whole small dataset
- [tests/protection/test_presidio_detector.py](../../tests/protection/test_presidio_detector.py): the real analyzer and model
