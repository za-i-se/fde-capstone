# ADR 0037: A file somebody hands over is inspected before anything of it is admitted

- Status: Accepted (2026-12-15). Builds on ADR 0026 (uploads are taken unopened and read by a separate process) and on the protection rules of ingestion.
- Requirements: VULN-00 (the seed pack), SEC-19 (untrusted text is treated as data), PNL-10 (data cleaning)

## Context

The assessment panel hands over a seed pack during the presentation: a starter service and sample data with at least one seeded issue. The pack may be code to repair (prepared for: the playbook and `make seed-scan`) or data to feed into the system, with something bad mixed in, to see whether the system stops it.

Ingestion reads six sources in formats of our own, down to the column names. A stranger's file has other names. Fed to ingestion as it is, every row would be set aside as "wrong format", which is correct and shows nothing: not what was dangerous, not what was merely different.

## Options considered

1. **Feed the file to ingestion as it is.** No new code. Everything is rejected for its format; the bad rows cannot be told from the good ones.
2. **Map the columns by hand on the day.** Works for one file, under time pressure, with a live audience, and still gives no reason per row.
3. **An inspection of its own** (chosen): read anything, trust nothing, write nothing, and say per file and per row what would be stopped and why.
4. **Let a language model look at the file.** It would read attacker-controlled text as part of its input, cost a call per row, and give a different answer on a second run. Rules do not.

## Decision

`make inspect F=<file, folder or zip>` runs `riskcopilot.inspection`.

- **Nothing is run and nothing is stored.** The inspection reads bytes. It does not write to a table of the system and does not unpack an archive to disk.
- **What a file is, is judged by its content.** The name and the extension are only compared with it; a file that is not what its name says is reported.
- **Three levels.** A whole file is refused (a program or script, a PDF with JavaScript, an opening action or an embedded file, an archive whose member leaves the folder, a link, an archive made to fill a disk, XML that defines entities, a damaged file). A row is stopped with its reason (a verification value written into a text, PIN or stripe data, a secret, a spreadsheet formula, script, a database command, text written to steer a language model, a path that leaves its folder, hidden control characters, a broken amount or date, a date in the future, a repeated ID, another number of values than the header has). A row that passes is looked at as a transaction.
- **A card number in clear does not stop a row.** It is what tokenisation is for: it is counted, and on admission a token would replace it, as in ordinary ingestion. A verification value in a column of its own is removed in the same way (POL-007); written into a text it cannot be cut out with certainty, so that row stays out.
- **Columns are found by meaning.** A table of other names for our fields; a name is compared whole first and then by its ending, cut between words only ("payment.card.number", "cardCvv"; "company" is not a card number). Columns nobody recognised are named in the report and get every security check all the same.
- **Fraud by rules a person can check on the file itself**, not by the model: the same card five times in ten minutes, the same amount to the same merchant again within two minutes, five declines in thirty minutes, a device used by four customers, a network address used by eight, an amount among the largest of the file and twenty times the usual one. The model was trained on our fields and our history; a score for data it has never seen the like of would mean nothing.
- **No value that was found leaves the inspection.** The report holds row numbers, column names and counts.
- **The status says what happened.** 1 when a file was refused or a row stopped, 0 when everything would enter. Suspected fraud does not change it: raising an alert is the system's work, not a reason to shut a file out.

## Checked (2026-12-15)

- A practice pack of seven files: a program named `.pdf`, a PDF with JavaScript, a zip with `../../` in a member's name and XML with entities were refused; in a transaction table with a stranger's header ("Transaction ID", "Txn Date", "Amt", "Card Number"), 8 of 81 rows were stopped, each under its own reason, 80 card numbers were counted for protection, and 12 rows were named for fraud by four rules.
- The full synthetic transaction file of this project (50,000 rows) took 21 seconds. Measured against its labels, the rules named 219 rows, of which 192 were fraud (precision 0.88). They find 3% of the fraud in that file: they are a first look at an unknown file, not a replacement for the model, which finds 92% on its own data.
- 26 tests: every refusal, every reason that stops a row, what is counted without stopping, the rules for fraud, and that neither the terminal text nor the JSON holds a card number, a verification value or a secret that was found.

## Trade-offs

- **The inspection admits nothing.** It says what would enter. Bringing the passing rows into the system through ordinary ingestion is the next step and is not built.
- **The rules for fraud are few and plain.** They name what is conspicuous in any file. Fraud that only shows against months of history is the model's work, and the model needs our fields.
- **Rows are numbered as data rows**, the header not counted; in a CSV, row 1 is line 2.
- **An image is read only where Tesseract is installed**; elsewhere the report says that it was not read.

## Where in the code

- `src/riskcopilot/inspection/kinds.py`: what a file is; what a PDF would run; what an archive holds.
- `src/riskcopilot/inspection/columns.py`: other names for our fields; matching at word boundaries.
- `src/riskcopilot/inspection/checks.py`: what stops a row, what is protected instead; dates and amounts as strangers write them.
- `src/riskcopilot/inspection/patterns.py`: the six rules for fraud.
- `src/riskcopilot/inspection/report.py`: reading, the report, the text for the terminal.
- `src/riskcopilot/inspection/__main__.py`, `Makefile` (`inspect`): the command.
- `tests/inspection/test_inspection.py`.
