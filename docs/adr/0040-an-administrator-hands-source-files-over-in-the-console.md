# ADR 0040: An administrator hands source files over in the console; the intake inspects, takes in and scores them

- Status: Accepted (2026-12-16). Builds on ADR 0026 (files taken unopened, read by the intake), ADR 0036 (staging on Azure Container Apps) and ADR 0037 (a handed-over file is inspected before anything is admitted).
- Requirements: ING-01 to ING-05 and ING-08 to ING-10 (every source of the brief but merchant evidence, which is submitted on its dispute), SEC-19 (what arrives from outside is data)

## Context

The sources of the brief (transactions, chargeback files of two networks, device logs, complaints, policies) could be taken in only from a folder, by a command or by the intake watching a file share. That is how a bank's file transfer arrives, but in a demonstration, and for a team without a shell on the servers, a file must be handed over where the work is done: in the console. The same file must still meet the inspection of ADR 0037: a file with a card number in the wrong place, active content or a program is refused whole, a bad row is stopped.

On staging there was no event stream and no worker (ADR 0036): transactions published to a stream would never have been scored. Since 2026-12-16 staging has both, and there the intake publishes to the stream ([ADR 0043](0043-staging-runs-the-event-stream-the-worker-and-the-dashboards.md)); scoring in the intake stays the default everywhere else.

## Options considered

1. **The API reads and ingests the file in the request.** One step, an answer at once. But the API would open what a stranger sent, hold the ingestion's rights (the owner role) and wait minutes on a large file.
2. **The API stores the file unopened; the intake inspects and takes it in** (as merchant evidence, ADR 0026). The API keeps its own narrow rights; the person sees the outcome a few seconds later.
3. **Upload to the file share** the intake already watches. No new code in the API, but a person needs a storage key, and there is no record of who handed what over.

## Decision

Option 2.

- **Only an administrator** hands over and lists source files (`submit_source_files`, a new permission of the administrator role). Analysts and merchants get 403, recorded in the audit log.
- **The API** (`POST /api/source-files?name=...`, body is the file) checks the size (5 MB), that the name is one of the kinds the receiving desk reads (`.csv .json .jsonl .xml .txt .eml .pdf .zip`; the name only routes the file, the content decides) and a limit of 30 an hour. It writes a row to `source_files` (status `received`, size, SHA-256, who) and the file, unopened, to the inbox as `source-<ID>__<name>` with mode 600 and `O_EXCL`. The folder part and odd characters of the name are dropped.
- **The intake**, on each round, takes up to ten waiting files: a file whose content was taken in before is `seen_before`; otherwise the receiving desk (ADR 0037) inspects it, shapes transactions and chargebacks into our formats and hands them to ingestion. Its outcome is written on the row (`taken_in`, `refused`, `held`, `failed`) with counts and the kinds of findings (for example `CARD_NUMBER ×3` protected), never a value. Then the file is deleted: a refused file may hold a card number, and a file that is not kept cannot leak.
- **What a file is, is decided by its content** (the receiving desk, shared with the folder route):
  - transactions: a CSV, a JSON array or JSON Lines in which a transaction ID, an amount and a time are found;
  - chargebacks: network A's CSV (`dispute_id`, `reason_code`, `txn_id`) or network B's XML (`<ChargebackFile>`);
  - device and gateway logs: JSON or JSON Lines with `event_id`, `ts`, `source` and `event`, handed on with their numbers and nested objects as they were;
  - complaints: JSON or JSON Lines with `complaint_id`, `received_at` and `body`; an e-mail (`.eml`), named `EML-` and twelve characters of its hash so that the same mail is one complaint; a plain text, as one complaint received when it was handed over (`TXT-` and its hash, the first short line as its subject);
  - a risk policy: a PDF. Its ID is taken from the name when the name starts with one (`POL-021 Refund limits.pdf` -> `POL-021`, title "Refund limits"), else made from the hash and noted. The text is cut into sections by the house format of our policies (six header lines, then headed sections);
  - an image is held: it is a merchant's evidence and is submitted on its dispute (ADR 0026).
- **Complaints and policies become searchable in the same round**: the new documents are cut into passages at once (keyword search has them), and the vector index is brought up to date when it is there; otherwise `make index` adds the vectors later.
- **Transactions are scored in the same round**: ingestion publishes to an in-memory stream and the worker's own loop scores, stores and raises alerts from it on the application role. The same code works locally and on staging, with or without a broker.
- **The console** shows a "Source files" screen to administrators: a form, and a table of the latest files with their status, what was found and what scoring did. It reads the list again every three seconds while a file is being read.

## Checked (2026-12-16)

- Tests: an administrator's file waits unopened and private; an analyst and a merchant are refused for both actions; an empty file and an `.exe` are refused and recorded; two payments are inspected, taken in with tokens and scored in one round and the file is gone; a program named `.csv` is refused; the same content a second time is `seen_before`; the list never shows a card number ([test_source_files.py](../../tests/access/test_source_files.py), [sources.test.mjs](../../tests/console/sources.test.mjs)).
- Phase 2 tests: logs and complaints in JSON Lines keep their types; an e-mail sent twice is one complaint; a text becomes a complaint with its subject; a PDF becomes policy POL-021 from its name, another gets an ID and says so; transactions in JSON and JSON Lines are taken in as transactions; an image and an unknown table are held; through the real ingestion, two log events are stored and the e-mail complaint and a policy become documents with passages for search ([test_receiving.py](../../tests/receiving/test_receiving.py), [test_source_files.py](../../tests/access/test_source_files.py)).
- Locally through the API: an analyst got 403; the administrator's three payments were taken in (three card numbers protected), scored and stored; a shell script named `run.csv` was refused; `tool.exe` was refused at once; the list held no card number.

## Trade-offs

- **A policy's ID comes from the file's name, not from its text.** Reading the PDF to find "Policy ID:" would open it before ingestion does; an administrator names the file instead. A PDF that does not follow the house format is stored but may give no passages for search.
- **A plain text is always a complaint.** A note that is not one is taken in as one; the administrator is the only one who hands files over here.
- **No original is kept.** A file that was refused cannot be looked at again; the outcome and the kinds of findings are what remains. To check it again, the sender sends it again.
- **Scoring in the intake** rebuilds the scorer's state from the database for each file with transactions. That costs seconds, not minutes, at this volume; a production system would publish to the stream and let the workers score.
- **The limit of 5 MB** is the API's limit for every upload; a bank's daily file is larger and belongs on the file transfer route.

## Where in the code

- [access/source_files.py](../../src/riskcopilot/access/source_files.py): `submit`, `listing`, `safe_name`, `path_name`
- [receiving/console.py](../../src/riskcopilot/receiving/console.py): `take_in_source_files`, `summary`, `status_of`, in-memory scoring in `_score`, the search index in `_index`
- [receiving/shape.py](../../src/riskcopilot/receiving/shape.py): `what_it_is`, `json_records`, `complaint_email`, `complaint_text`, `policy`; [receiving/__main__.py](../../src/riskcopilot/receiving/__main__.py): `_document`, `_hand_on`, `write_files`
- [ingestion/intake.py](../../src/riskcopilot/ingestion/intake.py): the intake's round calls `take_in_source_files`
- [api/routes.py](../../src/riskcopilot/api/routes.py): `hand_over_source_file`, `source_file_list`
- [db/migrations/0028_source_files.sql](../../src/riskcopilot/db/migrations/0028_source_files.sql)
- [console/static/js/sources.js](../../src/riskcopilot/console/static/js/sources.js), the menu entry in [app.js](../../src/riskcopilot/console/static/js/app.js)
- [access/roles.py](../../src/riskcopilot/access/roles.py): `SUBMIT_SOURCE_FILES`
