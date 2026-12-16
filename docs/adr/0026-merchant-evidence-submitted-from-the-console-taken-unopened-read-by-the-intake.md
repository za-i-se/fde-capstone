# ADR 0026: A merchant user submits evidence from the console; the API takes the file unopened and a separate intake reads it

- Status: Accepted (2026-12-14)
- Requirements: ING-06, ING-07, NEG-02, SEC-14, SEC-19, LEAK-01 to LEAK-03, UI-03, NFR-09, NFR-15

## Context

In a chargeback the evidence comes from the merchant: the order confirmation, the proof of delivery, the customer's history, the support notes. The payment gateway collects it and files the representment with the network before the deadline. The brief asks for the ingestion of "merchant evidence (PDF and images, via OCR)" and names a "merchant user", who must not reach another merchant's records by changing an ID.

As built until now, evidence arrived only as a batch: a folder of files read by the ingestion command. The console showed a merchant user their disputes and gave them no way to act on them. The person who owns the evidence had no way to hand it in.

A file from outside is the most hostile input this system takes. It is parsed by large libraries (a PDF reader, an image decoder, an OCR engine), and its text holds a customer's name, address and contact details in clear. Until now those two facts were confined to the ingestion process, which holds the keys for protection and is not reachable from the network.

## Options considered

**Who submits**: a dispute analyst on the merchant's behalf; or the merchant user.

**Where the file is read**: in the API, in the request that brings it (the person sees the result at once); or the API only stores the file, and the existing ingestion reads it in a process of its own.

**How the file is sent**: a form upload (multipart), which needs one more library; or the file as the body of the request.

**What decides what a file is**: its name and the type the browser sends; or its first bytes.

## Decision

- **The merchant user submits, for a dispute of their own merchant only** (a new permission, `submit_evidence`, held by the merchant user role alone). Another merchant's dispute is refused with the same sentence as a dispute that does not exist, and the attempt is an audit row that knows the difference. Staff do not submit; they see what was submitted.
- **The API takes the file and opens nothing** ([uploads.py](../../src/riskcopilot/access/uploads.py)). It checks the person and the dispute, that the dispute is open, the kind of evidence (one of four), the size (5 MB), the format by the first bytes (PDF, PNG or JPEG), that the same file was not already submitted, and the rate (ten files an hour for one dispute). Then it writes the file into an inbox folder under the upload's own ID, readable by the service's user only, and a row with the status "received". The answer is 202.
- **A body over the limit is not read to its end.** One that announces more than 5 MB is not read at all.
- **The name of the file is never used and never stored.** A file name can hold a customer's name. Neither is the content type the browser sends.
- **The intake reads the file** ([intake.py](../../src/riskcopilot/ingestion/intake.py)), in a process of its own with the ingestion's rights: it checks the file before reading text (it is there; a PDF has at most 20 pages; an image decodes), hands the uploads of one dispute to the ordinary ingestion as one pack (the same reader, the same protection, the same last checks as for any evidence), writes the outcome on the row and in the audit log, and deletes the clear file whatever the outcome.
- **The new document is searchable at once**: its chunks are written with it, and the vector index is brought up to date. When the vector database is away the upload is still added, and `make index` repairs later.
- **What the merchant user sees**: which kinds of evidence the dispute needs, which are on file and which are missing; and for each file they submitted, what it was said to be, when it came, and whether it is being read, was added or was not accepted, with a reason that holds nothing of the file. Not the text of any document.
- **Only the intake changes an upload's row.** The application role may insert and read.

## Checked (2026-12-14)

Tests ([test_uploads.py](../../tests/access/test_uploads.py), [test_api.py](../../tests/api/test_api.py)):

| Check | Result |
|---|---|
| A merchant user submits a PDF for an own open dispute | file in the inbox under the upload's ID with mode 0600; row "received"; audit row |
| Another merchant's dispute, and an ID that does not exist | the same refusal; no file, no row; the audit row records which it was |
| An analyst, a support agent, nobody logged in, a request without the console's header | refused |
| A renamed program, a web page, an empty file, a file over 5 MB, an unknown kind | refused with a reason, recorded, nothing in the inbox |
| The same file again; the eleventh file in an hour; a dispute that is no longer open | refused |
| Intake on a PDF that names a customer with email and phone | document added as protected text; none of the three in the document, its chunks or the row; the dispute no longer lacks that kind; file deleted |
| Intake on a scan (JPEG) | read by OCR, protected in the strict mode, added without the customer's data |
| Intake on a broken PDF, a PDF of more than 20 pages, a file that is gone, next to a good one | three rejected with their reasons, one added; every file deleted |
| The application role tries to change or delete an upload | refused by the database |

In a browser, on the full dataset, as the demo users: the merchant user of M-20431 opened dispute CB-27805 (missing order confirmation and delivery proof), submitted a PDF as delivery proof, saw "Received, being read" and a few seconds later "Added to the dispute" with only the order confirmation still missing. The stored document reads "Customer: NAM_… Email: EML_… Phone: PHN_…". The same person's request for another merchant's dispute and for an unknown ID got the same refusal. An analyst then saw the document in the evidence pack and the list of what the merchant submitted, and no form.

## Added on 2026-12-16: an analyst's files on a case, the same way, and the original is never kept

Analysts asked to attach what reaches them outside the system: a bank's answer, a merchant's letter, a screenshot. Two ways were weighed. **A**: keep only the text, protected like any ingested document. **B**: also keep the original and let the case's analyst and a level 2 approver open it under the unmask rule. B was not taken: a file may show a full card number or a CVV, and a CVV may not be stored after authorisation even encrypted, while this system's strongest promise is that it stores neither in any form; a whole file sent to a browser can also be saved, which breaks the promise that a clear value is on screen for seconds only. A keeps every boundary as it was.

- **Taken like merchant evidence.** Those who write investigation notes attach, to an open case; a PDF, PNG or JPEG of at most 5 MB judged by its first bytes; a PDF with scripts, forms or embedded files is refused; ten files an hour a case; the same file once. The API writes it unopened to the inbox (mode 0600) and a row "received" ([migration 0025](../../src/riskcopilot/db/migrations/0025_case_files.sql)).
- **Read by the intake, kept as protected text only.** The text is read inside the clear zone (OCR for an image, which is then protected strictly), the case's own customer's name, email and phone are read back from the vault to be found even without a label, every sensitive value becomes a token, the text is stored on the row, and the file is deleted whatever the outcome.
- **Read by the people who read notes**, on the case page; nobody else sees that a file exists. The text is not indexed for search or sent to the model in this release.
- **Checked**: tests attach a bank's letter that names the customer without a label and shows a card number, a CVV and an account number made at run time; none of them is in the stored text, the file is gone, and a support agent is refused. A web page, an active PDF, an unknown kind and a repeated file are refused with a reason and recorded.

## Trade-offs

- **The result is not immediate.** The merchant sees "received" first and the outcome a few seconds later (the page looks again every three seconds). In return, parsing and clear text stay out of the API.
- **The intake has to be running** (`make intake`). When it is not, uploads wait as "received" and nothing is lost.
- **Clear files lie on disk for a short time**, in a folder only the service's user can read. On a shared deployment that folder must be encrypted storage that the API can write and only the intake can read; here both run as the same user on one machine.
- **No malware scan.** The limits are format by content, size, pages, and reading the file outside the API. A scanner belongs before the intake in production and is not built.
- **Names are found less well in a single file than in a batch.** In a batch, a name that stands after a label in one document of a dispute is looked for in all its documents. A file submitted alone has only itself and the name model. The test files name the customer after a label and in running text, and nothing was left; a scan or a note without any label leans on the name model and on the strict mode for OCR text.
- **The declared kind is the merchant's word.** A file submitted as "delivery proof" counts as one for completeness when it can be read; the existing check tells the analyst when a document does not look like what it was declared to be, and does not stop the upload.
- **A rejected file is deleted too**, so a merchant who asks why has only the reason on the row.
- **The rate limit is per dispute, not per merchant**, and ten files an hour is a guess.
- **A merchant user cannot withdraw or replace a file.** A wrong file stays as evidence until an analyst disregards it.
- **An analyst cannot submit on a merchant's behalf.** Evidence that arrives by email still goes through the batch ingestion.

## Where in the code

- [src/riskcopilot/access/uploads.py](../../src/riskcopilot/access/uploads.py): `submit`, `refuse_too_large`, `format_of`, `uploads_of`, `evidence_needed`
- [src/riskcopilot/ingestion/intake.py](../../src/riskcopilot/ingestion/intake.py): `take_in`, `unusable`, `main`
- [src/riskcopilot/db/migrations/0015_evidence_uploads.sql](../../src/riskcopilot/db/migrations/0015_evidence_uploads.sql): the table and what each role may do with it
- [src/riskcopilot/access/roles.py](../../src/riskcopilot/access/roles.py): `SUBMIT_EVIDENCE`
- [src/riskcopilot/api/routes.py](../../src/riskcopilot/api/routes.py): `file_body`, `submit_evidence`; [src/riskcopilot/access/views.py](../../src/riskcopilot/access/views.py): `get_dispute`
- [src/riskcopilot/console/static/js/disputes.js](../../src/riskcopilot/console/static/js/disputes.js): `submitBlock`, `uploadsTable`; [api.js](../../src/riskcopilot/console/static/js/api.js): `sendFile`
- [src/riskcopilot/config.py](../../src/riskcopilot/config.py): `upload_inbox_dir`; [Makefile](../../Makefile): `intake`
- [tests/access/test_uploads.py](../../tests/access/test_uploads.py), [tests/api/test_api.py](../../tests/api/test_api.py)
