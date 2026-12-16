# ADR 0040: An administrator hands source files over in the console; the intake inspects, takes in and scores them

- Status: Accepted (2026-12-16). Builds on ADR 0026 (files taken unopened, read by the intake), ADR 0036 (staging on Azure Container Apps) and ADR 0037 (a handed-over file is inspected before anything is admitted).
- Requirements: ING-01, ING-04 and ING-05 (transactions and both chargeback formats from the console), SEC-19 (what arrives from outside is data)

## Context

The sources of the brief (transactions, chargeback files of two networks, device logs, complaints, policies) could be taken in only from a folder, by a command or by the intake watching a file share. That is how a bank's file transfer arrives, but in a demonstration, and for a team without a shell on the servers, a file must be handed over where the work is done: in the console. The same file must still meet the inspection of ADR 0037: a file with a card number in the wrong place, active content or a program is refused whole, a bad row is stopped.

On staging there is no event stream and no worker (ADR 0036): transactions published to a stream would never be scored.

## Options considered

1. **The API reads and ingests the file in the request.** One step, an answer at once. But the API would open what a stranger sent, hold the ingestion's rights (the owner role) and wait minutes on a large file.
2. **The API stores the file unopened; the intake inspects and takes it in** (as merchant evidence, ADR 0026). The API keeps its own narrow rights; the person sees the outcome a few seconds later.
3. **Upload to the file share** the intake already watches. No new code in the API, but a person needs a storage key, and there is no record of who handed what over.

## Decision

Option 2.

- **Only an administrator** hands over and lists source files (`submit_source_files`, a new permission of the administrator role). Analysts and merchants get 403, recorded in the audit log.
- **The API** (`POST /api/source-files?name=...`, body is the file) checks the size (5 MB), that the name is one of the kinds the receiving desk reads (`.csv .json .jsonl .xml .txt .eml .pdf .zip`; the name only routes the file, the content decides) and a limit of 30 an hour. It writes a row to `source_files` (status `received`, size, SHA-256, who) and the file, unopened, to the inbox as `source-<ID>__<name>` with mode 600 and `O_EXCL`. The folder part and odd characters of the name are dropped.
- **The intake**, on each round, takes up to ten waiting files: a file whose content was taken in before is `seen_before`; otherwise the receiving desk (ADR 0037) inspects it, shapes transactions and chargebacks into our formats and hands them to ingestion. Its outcome is written on the row (`taken_in`, `refused`, `held`, `failed`) with counts and the kinds of findings (for example `CARD_NUMBER ×3` protected), never a value. Then the file is deleted: a refused file may hold a card number, and a file that is not kept cannot leak.
- **Transactions are scored in the same round**: ingestion publishes to an in-memory stream and the worker's own loop scores, stores and raises alerts from it on the application role. The same code works locally and on staging, with or without a broker.
- **The console** shows a "Source files" screen to administrators: a form, and a table of the latest files with their status, what was found and what scoring did. It reads the list again every three seconds while a file is being read.

## Checked (2026-12-16)

- Tests: an administrator's file waits unopened and private; an analyst and a merchant are refused for both actions; an empty file and an `.exe` are refused and recorded; two payments are inspected, taken in with tokens and scored in one round and the file is gone; a program named `.csv` is refused; the same content a second time is `seen_before`; the list never shows a card number ([test_source_files.py](../../tests/access/test_source_files.py), [sources.test.mjs](../../tests/console/sources.test.mjs)).
- Locally through the API: an analyst got 403; the administrator's three payments were taken in (three card numbers protected), scored and stored; a shell script named `run.csv` was refused; `tool.exe` was refused at once; the list held no card number.

## Trade-offs

- **Device logs, complaints, policies and transactions as JSON** pass the inspection but are `held`: the receiving desk shapes only transactions CSV and the two chargeback formats so far. They are taken in by the folder route until the desk shapes them too.
- **No original is kept.** A file that was refused cannot be looked at again; the outcome and the kinds of findings are what remains. To check it again, the sender sends it again.
- **Scoring in the intake** rebuilds the scorer's state from the database for each file with transactions. That costs seconds, not minutes, at this volume; a production system would publish to the stream and let the workers score.
- **The limit of 5 MB** is the API's limit for every upload; a bank's daily file is larger and belongs on the file transfer route.

## Where in the code

- [access/source_files.py](../../src/riskcopilot/access/source_files.py): `submit`, `listing`, `safe_name`, `path_name`
- [receiving/console.py](../../src/riskcopilot/receiving/console.py): `take_in_source_files`, `summary`, `status_of`, in-memory scoring in `_score`
- [ingestion/intake.py](../../src/riskcopilot/ingestion/intake.py): the intake's round calls `take_in_source_files`
- [api/routes.py](../../src/riskcopilot/api/routes.py): `hand_over_source_file`, `source_file_list`
- [db/migrations/0028_source_files.sql](../../src/riskcopilot/db/migrations/0028_source_files.sql)
- [console/static/js/sources.js](../../src/riskcopilot/console/static/js/sources.js), the menu entry in [app.js](../../src/riskcopilot/console/static/js/app.js)
- [access/roles.py](../../src/riskcopilot/access/roles.py): `SUBMIT_SOURCE_FILES`
