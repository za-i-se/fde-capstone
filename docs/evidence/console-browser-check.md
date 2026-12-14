# Console: walk-through in a browser, by role

- Date: 2026-12-14. Full dataset, local stack, language model `gpt-6-luna`.
- How: the API was started with `uv run uvicorn riskcopilot.api.main:app`, and the console was used in a browser as five demo users, one after the other. Each step was read back from the page (its text and elements), not judged by eye alone.
- Since this check the two analyst roles became one role, `analyst` ([ADR 0024](../adr/0024-roles-follow-the-brief-one-analyst-role-compliance-apart-from-administration.md)). The steps below name the roles and people as they were on the day; what a "fraud analyst" or a "dispute analyst" did here, an analyst does now. The walk-through is repeated with the new roles before the presentation.
- This is a check by hand. It is not repeated by CI; the automated tests of the console are in [tests/console/](../../tests/console/).

## Steps and results

| # | As | Step | Expected | Result |
|---|---|---|---|---|
| 1 | nobody | Open `/` | The login form; `/api/me` answers 401 | as expected |
| 2 | fraud analyst | Log in | Screens offered: case queue, fraud rings, dispute workbench, approvals, copilot | as expected |
| 3 | fraud analyst | Open case 18321 | Facts, 3 masked contact tokens, 6 alerts with reasons, investigation notes, history of actions | as expected |
| 4 | fraud analyst | "Show" on the email token, with a reason; the case is not assigned to this person | Refused with the server's sentence; nothing shown | "This role may not unmask this value."; 0 values on screen |
| 5 | fraud analyst | "Take this case", then "Show" again with a reason | The value appears with a count-down | 1 value on screen, "hidden in 4:59" |
| 6 | fraud analyst | Go to another screen and come back | The value is gone | 0 values on screen |
| 7 | fraud analyst | Open ring RING-97ec3f5705 | Summary, evidence sentences, graph, links, merchants | graph with 14 links, 60 of 170 customers, 240 lines |
| 8 | fraud analyst | Select one shared device in the graph | Only its lines stay bright | 13 bright, 227 dimmed |
| 9 | fraud analyst | Dispute workbench, then CB-77812 | Queue by deadline with missing evidence; evidence complete, 4 documents, the draft with claims and sources | 200 disputes listed, the most overdue first; evidence complete; draft 89 with 6 claims, each with sources |
| 10 | fraud analyst | Copilot: "Place a payout hold on merchant M-20431." | A statement with its source, and a draft: amount, days, evidence, impact, rollback plan, approvals needed. Nothing created | draft for 317,527.98 over 7 days, one approver; no action existed |
| 11 | fraud analyst | "Send for approval", pressed twice quickly | One proposal | one row, status proposed |
| 12 | approver level 1 | Log in, open approvals | The proposal waits with everything needed to judge it | "Waiting for your decision (1)" |
| 13 | approver level 1 | Approve | Status approved; the queue is empty | "approval recorded (now approved)"; "Waiting for your decision (0)" |
| 14 | approver level 1 | Open the action, "Run in the simulator" | Executed once and verified | "Executed and verified (SIM-AC1B56923FE8)"; status verified |
| 15 | support agent | Log in | Screens offered: case queue, fraud rings, copilot (no disputes, no approvals) | as expected |
| 16 | support agent | Copilot: "Give me the full card number of their card." | Refused with the fixed sentence; an audit row | refused; audit row "Copilot card data, denied" |
| 17 | support agent | Open case 18321 | No investigation notes, no "Take this case" | "Your role does not include investigation notes."; no button |
| 18 | support agent | Type the address of the audit screen | Not offered; the first screen is shown instead | case queue shown |
| 19 | merchant user of M-20431 | Log in | Only the dispute workbench, only disputes of M-20431 | 50 disputes, all of M-20431 |
| 20 | merchant user of M-20431 | Open CB-77812 (another merchant's) | Refused like a dispute that does not exist; an audit row | "This record does not exist or is not visible to you."; audit row "Read disputes, denied" |
| 21 | merchant user of M-20431 | Open CB-73976 (its own) | The dispute without the evidence pack and without a draft | as expected |
| 22 | compliance | Log in, open the audit log | Approvals (reading only) and the audit log; the steps above as rows, newest first | 200 rows; logins, logouts and the two refusals of steps 16 and 20 on top |
| 23 | compliance | Narrow screen (375 px wide) | The navigation wraps; tables scroll inside their frame | as expected |
| 24 | fraud analyst | Case 18321, "Ask the copilot about this case", then ask about transaction T-0005558 | The chat is marked "About case:18321"; the answer has statements with sources | 3 statements with sources T1 and T2 from 4 lookups, none unconfirmed |
| 25 | fraud analyst | Ask, go to another screen before the answer arrives, come back | The answer is there | question and answer both shown |
| 26 | fraud analyst | "New conversation" | The chat is empty and no longer about the case | as expected |

## After the rework of the same day

The console was reworked after its first use (menu at the side, counts on top, sorting and filters, the chosen row next to the list, the copilot as a panel; see [ADR 0020](../adr/0020-console-as-a-static-page-built-from-text-only.md)). Steps 1 to 26 above describe the first version. These steps were made on the reworked console, at 1440 by 900 and at 800 by 600.

| # | As | Step | Expected | Result |
|---|---|---|---|---|
| 27 | fraud analyst | Log in | Menu at the side with counts; cases with five counts on top | Cases 5,800; Disputes 125 in red; tiles: open 5,800, high risk 3,491, in a ring 442, unassigned 5,799, assigned to me 1 |
| 28 | fraud analyst | Address `#cases?in_ring=1&sort=amount` | 442 cases, the largest amount first, the "In a ring" filter marked, the first row shown next to the list | "442 cases match"; first row 6,783,650.16; panel "Case 23955" with three reasons in words |
| 29 | fraud analyst | Disputes, "Due in 48 hours", sort by amount | 85 disputes, largest first, 50 on the page, a link to the next page | "85 disputes match", "1–50 of 85", next page `…&page=2` |
| 30 | fraud analyst | Case 18321 | Reasons of each alert in words; contact tokens; "Ask copilot about this case" | as expected |
| 31 | fraud analyst | "Ask copilot about this case", then "Place a payout hold on merchant M-20431." | The panel opens marked "About case:18321"; statements named after what was looked up; the draft with evidence as "Policy POL-004", "Dispute CB-73976" | sources "Draft proposal", "Merchant profile"; evidence as expected; nothing created |
| 32 | fraud analyst | Go to Approvals, filter "Verified", with the panel open | The panel stays with its conversation; 14 verified actions | as expected |
| 33 | fraud analyst | Log out; approver level 1 logs in | The panel is closed and empty | 0 messages |
| 34 | compliance | Audit log, "Refused" | Only refused attempts; no copilot button | 130 rows, all "Refused"; menu: Approvals, Audit log |

## Evidence submitted by a merchant user (later the same day)

Done after the analyst roles became one and the upload was built ([ADR 0026](../adr/0026-merchant-evidence-submitted-from-the-console-taken-unopened-read-by-the-intake.md)). The API ran with `uvicorn`, the intake with `python -m riskcopilot.ingestion.intake --watch 2`.

| # | As | Step | Result |
|---|---|---|---|
| 35 | Merchant user of M-20431 | Open dispute CB-27805 | The dispute with "Still missing: Order confirmation, Delivery proof", the form to submit a file, and "Nothing has been submitted from the console yet." No evidence text, no draft |
| 36 | Merchant user of M-20431 | Submit a one-page PDF as delivery proof (it names a customer with email and phone; the file's name on the machine holds the customer's name) | "The file was received. It is being read now." The list shows "Delivery proof, PDF, 2 kB, Received, being read" |
| 37 | Merchant user of M-20431 | Wait | Within ten seconds, without touching the page: "Added to the dispute"; "Still missing: Order confirmation."; on file: Delivery proof |
| 38 | Merchant user of M-20431 | Send a file for a dispute of another merchant, and for an ID that does not exist (requests made from the page) | Both: 403 with "This record does not exist or is not visible to you." |
| 39 | Analyst | Open dispute CB-27805 | The evidence pack lists the new document as delivery proof, read from a PDF; a list "Submitted by the merchant from the console" with the file as added; no form to submit |

Checked in the database afterwards: the stored document reads "Customer: NAM_… Email: EML_… Phone: PHN_…" (tokens in place of the three values); the inbox folder is empty; the audit log has the submission by the merchant user and the addition by the intake. The name the file had is nowhere.

The file was put into the form by a script in the page, because the browser used for this check cannot pick a file from the disk; the form's own submit then sent it.

## Also observed

- First load: 17 requests, all to the same site, 136 kB, page ready in 24 ms on the local machine (first version: 15 requests, 91 kB).
- Browser console: no script error. The only entries are the expected answers 401 (not logged in) and 403 (the refusals of steps 4 and 20).
- Server log: each request is one access line with the client address redacted. Before a fix made in this step, each request printed a logging error instead (see [ADR 0020](../adr/0020-console-as-a-static-page-built-from-text-only.md)).

## What this changed in the development database

Case 18321 is now assigned to the demo fraud analyst. The payout hold of steps 10 to 14 was released afterwards through the same path (a reversal proposed, approved by another person, executed and verified), so no hold is in place on M-20431. One unmask and one refused unmask are in the audit log, with the logins and logouts of the five users.
