# ADR 0011: Documents are read table-aware; OCR text is protected strictly; names come from the case

- Status: Accepted (2026-12-13)
- Requirements: ING-06, ING-07, ING-10, ING-11, SCH-14, SEC-14, SEC-19, LEAK-04, LEAK-05, EVAL-06

## Context

Merchant evidence arrives as PDFs and as scanned images, policies as PDFs. Their text must be extracted before it can be protected, and extraction decides how well protection works. Step 2 measured that the text protector alone left 16 of 188 customer names readable in evidence (ADR 0008): the names in the merchant's support notes, which have no labelled field. The owner's rule is that a leak is prevented, not declared.

## Options considered

**PDF text**

1. **pypdf, plain text.** Small and already used in tests. A form field comes out as "Customer Vedant Doctor": the label and the value run together, so the rule that recognises a name after a label has nothing to hold on to.
2. **PyMuPDF.** Fast and table-aware, but AGPL-licensed.
3. **pdfplumber** (MIT). Finds tables and returns their cells, so a field can be written back as "Customer: Vedant Doctor".

**Scanned images**

1. Do not read them; register them without content.
2. **Tesseract** through pytesseract: a local program, no service, no cost per page.
3. A cloud OCR or a vision LLM: the clear image would leave the trust boundary before protection.

## Decision

- **PDFs are read with pdfplumber.** Tables are taken apart: a two-column table becomes "label: value" lines, a wider one "cell | cell" lines. Text outside tables keeps its reading order and the wrapped lines of a paragraph are joined. On the generated dataset the extracted text of all 180 evidence PDFs and all 20 policies equals the printed text (white space aside).
- **Images are read with Tesseract when it is installed.** If it is not, the image is registered as `unreadable` and nothing of its content is stored: an unread image never reaches a table, an index or a model.
- **OCR text is protected in strict mode.** OCR read the 20 scans with a median similarity of 0.99 and a minimum of 0.87 to the printed text, and its errors sit in exactly the values that matter. With the normal rules, 13 damaged values stayed readable in the stored text ("viraj.kohli87351 @mail.example", an IP with a stray space, a fingerprint with one wrong letter) although none was equal to its original. In strict mode the rule is "when in doubt, remove": words that mix letters and digits, runs of eight or more digits, email addresses with a space at the "@" and dotted numbers with stray spaces or commas are replaced by a marker. Dates, amounts and our own record IDs are kept.
- **A model's "name" that crosses a line break is ignored.** In OCR text the model joined the end of one line to the start of the next.
- **Names come from the case, not only from the text.** A document of a dispute is protected with two extra lists of known names: the names found after a label in any document of the same evidence pack, and the account holder of the dispute, read back from the vault inside the clear zone by the ingestion process (which holds the vault key anyway). The support note that says "Customer Yashvi Contractor called" is caught although it has no label and the model did not see a name.
- **Policies are not given to the name model.** They are written by the company and hold no customer data; the model would take department names for people. Their text still passes the rule-based steps.
- Every document records how its text was obtained (`direct`, `mime`, `pdf`, `ocr`, `unreadable`), so that whoever cites it can tell how far to trust it.

## Measured (full dataset, 200 evidence files for 94 disputes)

| Sensitive values written in the evidence files | 970 |
|---|---|
| Still readable character for character after ingestion | 0 |
| A name of which one word is still readable | 0 |
| Something within 0.75 similarity of a value still readable | 0 |

The check is `scripts/check_evidence_ingestion.py`; its counts are in [docs/evidence/evidence-ingestion-check.json](../evidence/evidence-ingestion-check.json). None of the 410 planted values is found in any table.

## Trade-offs

- **These zeros hold for this dataset.** The scans are clean compared with real ones (one font, no handwriting, no stamps), and every scanned document is a form with labels. A scan whose label is misread ("Custorner:") would not have its name recognised by the label rule; the account holder's name from the dispute is then the only net, and it fails if OCR damaged the name too.
- **Strict mode loses information.** A misread device fingerprint is removed, not tokenised, so an OCR document cannot be linked through that device. Harmless words that mix letters and digits are removed as well.
- **The name model still over-masks.** It takes some ordinary words for names ("Copy attached" became a name token in one note). The text stays safe and reads worse.
- **Reading the account holder from the vault** means ingestion decrypts a value it stored earlier. It does so inside the clear zone, with the key it already has, and shows the value to nobody; it is not an unmask in the sense of the unmasking policy, and it is not audited as one.
- **Tesseract is a system program**, not a Python package. It is installed in CI and on the developer machine, and is not yet in the application image: ingestion runs on the host. An ingestion container would need it.
- pdfplumber does more work than plain extraction. Ingesting the 220 documents takes about 12 seconds in total, including OCR and protection; its speed alone was not measured.

## Where in the code

- [src/riskcopilot/ingestion/documents.py](../../src/riskcopilot/ingestion/documents.py): `pdf_text` (tables back to "label: value") and `image_text` (OCR)
- [src/riskcopilot/ingestion/readers.py](../../src/riskcopilot/ingestion/readers.py): `EvidenceReader`: a dispute's files are read as a pack; `PolicyReader`
- [src/riskcopilot/protection/text.py](../../src/riskcopilot/protection/text.py): `LEFTOVERS`: what strict mode removes from OCR text
- [src/riskcopilot/ingestion/runner.py](../../src/riskcopilot/ingestion/runner.py): `_protect`: the dispute's account holder as a known name
- [src/riskcopilot/db/migrations/0004_document_extraction.sql](../../src/riskcopilot/db/migrations/0004_document_extraction.sql): how each document's text was obtained
- [scripts/check_evidence_ingestion.py](../../scripts/check_evidence_ingestion.py): the check for exact, partial and near leftovers
- [docs/evidence/evidence-ingestion-check.json](../../docs/evidence/evidence-ingestion-check.json): its result
- [tests/ingestion/test_documents.py](../../tests/ingestion/test_documents.py): extraction equals the printed text; damaged values are removed
