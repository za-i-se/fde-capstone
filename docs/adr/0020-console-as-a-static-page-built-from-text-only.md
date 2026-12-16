# ADR 0020: The console is one static page without a build step, built from text only; a clear value leaves the screen by itself

- Status: Accepted (2026-12-14)
- Requirements: UI-01 to UI-05, UNM-01, SQ-01 to SQ-06 (on screen), PRIV-06, API-02, SEC-12, LEAK-03

## Context

The brief asks for "a simple analyst console: case queue, ring graph view, dispute workbench, approval queue and copilot chat", and says that "unmasking is allowed only in the UI for entitled roles".

Everything the console shows was written by someone else: investigation notes, text read out of uploaded evidence, complaints, sentences of a language model. The screen is therefore one more exit through which such text could act (run a script in an analyst's browser and use their session) or leak. Steps 8a and 8b already made the API the place where access is decided; the console must not become a second place that decides, or a way around it.

## Options considered

**How the screens are built**

1. One static page with plain JavaScript modules, served by the API process, calling the JSON API. No build step, no outside script.
2. HTML rendered by the server (Jinja2 with htmx).
3. A framework with a build (React or Vue with Vite).

**How text from the API reaches the page**: as HTML strings with escaping at each place; or through one helper that only ever creates text nodes.

**Which buttons are shown**: all of them; by the role names the server reports; or by the permissions the server reports.

**How long an unmasked value stays**: until the person leaves the page; or until the time the server gave, removed by the page itself.

## Decision

- **A static page with plain JavaScript modules** (option 1): [index.html](../../src/riskcopilot/console/static/index.html), one style sheet and twelve scripts under `/static`, served by the same process as the API. The page holds no data; every screen asks the API with the session cookie, so what is on screen passed the same checks as any other call. The browser never sees a key or a role table.
- **The content security policy has no exception.** `default-src 'self'` with no `unsafe-inline`: the page has no inline script, no inline style and no inline event handler, and loads nothing from another site. Even text that reached the page as markup could not run a script or send data elsewhere.
- **The page is built from text only.** [dom.js](../../src/riskcopilot/console/static/js/dom.js) is the only way the console creates elements, and it has no path that takes an HTML string: text always becomes a text node. A test reads every script and fails on `innerHTML` and its relatives, on code built from strings, on inline styles, on browser storage, and on a `fetch` outside [api.js](../../src/riskcopilot/console/static/js/api.js).
- **Screens and buttons follow the permissions that `/api/me` reports** at that moment, not role names. This only keeps the screen tidy: a request from a button that should not have been there is refused by the server and recorded. One button is shown to everyone on purpose, "Show" next to a masked value, because who may unmask depends on the case and is decided by the database; a refusal there is an audit row like any other.
- **An unmasked value leaves the screen by itself.** It lives in one text node. It is removed when the time the server gave is up (never later than five minutes, whatever the server says), when the person hides it, when they go to another screen, and when they log out. It is not kept in a variable that outlasts the timer and not in browser storage.
- **A proposal is sent by a person with a button**, through the normal route. The chat shows the draft of step 8b with its evidence, impact, rollback plan and the approvals it would need; the person may rewrite the reason. The idempotency key is made when the draft is drawn, not when the button is pressed, so a double click or a retry creates one proposal.
- **A conversation can be about one case or one dispute.** Their screens link to the chat with the subject; the server keeps a conversation per person and subject (step 8b), and a new subject starts a new conversation. The chat panel is kept while the person looks at other screens, so an answer that arrives meanwhile is there on return.
- **The session cookie is out of the scripts' reach** (HttpOnly, step 8a). The scripts send the console header with every request; the server refuses a change without it.
- **The logic that can go wrong without a browser is tested without one**: dates, amounts (grouped from the text, so a large amount is never rounded by a float), the five-minute limit, the layout of the ring graph, the errors of the API. These run in Node from the same test command. The screens themselves were checked in a browser, by role.
- **A sixth screen, the audit log**, is shown to compliance. It is one table over a route that existed.
- **A seventh screen, users and roles**, is shown to the administrator (since 2026-12-16; [ADR 0024](0024-roles-follow-the-brief-one-analyst-role-compliance-apart-from-administration.md)). Until then an administrator who logged in was offered no screen at all, because the work of that role had only a command line.

## Measured (2026-12-14, full dataset, local)

| What | Result |
|---|---|
| Added dependencies and build steps | 0 and 0 (the image is unchanged except for 15 files in the package) |
| Size of the console | 17 files, 131 kB as written (40 kB compressed); 3,064 lines with comments in two languages |
| First load | 17 requests, all to this site, 136 kB; page ready in 24 ms on the local machine |
| Requests to other sites | 0 (the policy would refuse them; a test fails on any outside address in the files) |
| Walk-through in a browser, by role | fraud analyst, approver, support agent, merchant user, compliance: every step as expected ([console-browser-check.md](../evidence/console-browser-check.md)) |
| Chat to executed action | "Place a payout hold on merchant M-20431" gave a draft (317,527.98 over 7 days, one approver); sent with a double click: one proposal; approved by another person; executed once and verified |
| Unmask | refused for a case not assigned to the analyst (recorded); shown after the case was taken, with a count-down from 4:59; gone after leaving the screen and coming back |
| What each role is offered | support agent: no dispute workbench, no approvals, notes hidden; merchant user: the dispute workbench with 50 disputes, all of its own merchant, another merchant's dispute refused; compliance: approvals (reading) and the audit log |
| Tests | 9 on serving and on the content of the files (one of them runs the 26 tests of the logic in Node); 4 of the 9 fail when a script is given `innerHTML`, browser storage, a call to an unknown route and a function without a comment |

A defect the real server showed and the tests had not: the log safety net removed the arguments of every log record, and the web server's formatters read them again, so each request printed a logging error instead of its access line. The server's records now keep their arguments, each redacted on its own ([log_safety.py](../../src/riskcopilot/log_safety.py)); a test formats an access line, a start-up line and a line with an email address with the server's own formatters.

## Revised after the first use (2026-12-14)

The first version was used by its owner the same day and found wanting: every screen was one table, nothing showed how much work was waiting, the reasons of a score were shown as codes (`M_NEW_BENEFICIARY`), and the case list showed its first 100 rows in an order nobody could change, of which 3,043 had the same score. The console was reworked. The decisions above stand (static page, text only, one caller of the API, the content policy without exceptions); these were added:

- **A person sorts and filters the lists; the console does not rank for them.** A fixed "priority" was considered and dropped. Cases sort by score, alerts, amount in alerts, last alert or opening time, and filter by "in a ring", "unassigned", "mine" and "high risk"; disputes sort by urgency, deadline, amount or merchant, and filter by deadline bucket and missing evidence; actions and audit rows filter by status and outcome.
- **Sorting, filtering and paging happen on the server.** There are 5,800 open cases; the browser gets one page of 50 and the count of what matches. Only five (cases) and four (disputes) fixed names can be sorted by: a request cannot put its own text into the query, and a test sends `sort=c.max_score;--` and gets 422.
- **The state of a list lives in the address.** A sort header, a filter and a page link are ordinary links (`#cases?in_ring=1&sort=amount`), and the screen is drawn from the address alone, so back, reload and a copied link show the same list. [listing.js](../../src/riskcopilot/console/static/js/listing.js) holds this logic without touching the page and is tested in Node.
- **Numbers first.** Each list has its counts on top (open, high risk, in a ring, unassigned, mine; overdue, due in 48 hours, later, evidence missing), and each count is the link to the list filtered to it. The menu at the side carries the counts that ask for attention. They come from one route (`/api/overview`) that leaves out what the person's roles do not include.
- **The chosen row is shown next to the list**, with what it is, why it is there and the next steps, so that a person need not open a record to decide whether to open it.
- **Codes are shown as words, and the server owns the words.** The meanings of the reason codes come from the scoring code through `/api/reference`; references (`dispute:CB-73976`) are shown by kind and ID and link to their screen; a reversal is called a reversal; the sources of a copilot statement are named after what was looked up ("Merchant profile") instead of `T1`.
- **The copilot is a panel over the right side of every screen**, not a screen of its own. It can be opened about the case or dispute on screen, stays while the person moves between screens, and is emptied on logout. Since 2026-12-15 it lies over the screen instead of taking a column beside it: with a column of its own it pressed the lists together until their columns were cut off. Opened about a case or a dispute it names its subject and offers three questions that fit; the general sample questions are shown only when it has no subject, and only until the first question.
- **Score bars are drawn with SVG attributes**, because a width set through an inline style would need an exception in the content policy.

Checked again in a browser afterwards: [console-browser-check.md](../evidence/console-browser-check.md).

## Revised after the owner used the deployed console (2026-12-16)

- **The dispute screen shows what the customer wrote.** The work this console replaces was done by reading the customer's email or chat; the screen showed only the IDs of those messages, and the text had to be asked from the copilot. Staff who read disputes now see each message that names the payment or the dispute: how and when it arrived, its subject and its text. The text is the stored one, so card numbers, names, emails and phone numbers are tokens (they were replaced when the message was taken in); nothing clear reaches the page. A merchant user does not get these messages: they are what the customer told the operator.
- **A question in the copilot wraps.** The bubble of a question shared the class name `person` with the small mark for a person's ID, which keeps its text on one line; a long question ran out of the panel and the whole transcript scrolled sideways. The bubble has its own class now, and the transcript is one column that cannot grow past the panel, so a long ID or word breaks.
- **The numbers at the top of the Overview stand in one line.** One label wrapped and one number was larger, so the eight tiles had three heights. Labels stay on one line, every number has one size (the first is marked by colour), and the tiles of the three groups share one height.
- **The side menu stands above the screen** with a light edge and a shadow.
- **The disputes a customer wrote about can be listed alone** (a tile and a filter, "Customer wrote"): 209 of the 1,050 open disputes. Most have no message of the customer, because a cardholder complains to their own bank and the network passes on a reason code, not their words. The link was a search of 10,000 texts that took 31 seconds per list; the IDs a complaint names are now written down when it is stored ([migration 0023](../../src/riskcopilot/db/migrations/0023_complaint_references.sql)), and the dispute screen reads its messages from the same rows.
- **A refused unmask says what would make it possible.** An analyst who pressed "Show" on a case not assigned to them read "This role may not unmask this value", as if analysts never could. The rule is unchanged; the sentence now says to take the case first ([migration 0024](../../src/riskcopilot/db/migrations/0024_unmask_refusal_says_what_to_do.sql)).
- **A screen for every scored transaction, also those that raised no alert.** The console showed only what became an alert; why a payment was let through could not be looked up. The Transactions screen lists all scored transactions for staff who read transactions, narrowed to a band (no alert, review, high), found by the exact ID of a transaction, a customer or a merchant, and sorted and paged on the server by three fixed names. Next to the list: the score against the two thresholds in force, the reasons, and the case or dispute it led to. A score is cut to three decimals there, never rounded up, so that 0.149996 does not read as the threshold 0.150.
- **The numbers follow the server; the lists wait for the person.** Every five seconds, while the page is visible, the console asks again for counts only: the numbers next to the menu, and on the Transactions screen the four counts by band. When more transactions match than the list was drawn with, a button says how many ("3 new — show"); the rows are read again when the person presses it, because a list that moves while somebody reads it is worse than one that is a few seconds old. Asking from the page was chosen over a connection the server keeps open: it needs nothing new on the server, and a screen that is left or hidden stops asking ([live.js](../../src/riskcopilot/console/static/js/live.js)). These requests say in a header that the page sent them by itself, and the server does not count them as the person being there: without that, a page left open at an empty desk would ask every five seconds and never reach the 30 minutes after which a session ends. A test holds a session ten minutes old, sends the watching requests, and finds the time unchanged; after 31 minutes the watching request gets 401.
- **A case says whose score it shows, and the menu follows the data.** Scoring is done per transaction, but the case list showed one "Score" per case, as if the case had been scored. The column is now "Highest score" (the highest among the alerts of the case, with its band: `1.000 · High`, `0.150 · Review`), one sentence above the list says how a transaction becomes an alert and alerts become a case, and the menu runs in that order: Transactions, Cases, Fraud rings. The case stays the unit of work: assigning, closing with an outcome and the precision on the Overview all rest on it, and one customer's twelve alerts are one investigation. The score is a risk score, not a probability: a rule that fires sets it to at least 0.95, the model was trained on data in which fraud is 15% and is not calibrated, and 1.000 is a rounded 0.9999995 or more.
- **Tried and taken out the same day: an amount weighted by the score.** 1,764 of the 4,300 open cases share the highest score, and a column "alerted amounts, each times its score" told them apart. The owner found it a number nobody can read at a glance, and it is gone. Cases with the same score are in the order of their last alert; a person sorts by the plain amount in alerts when money decides.

## Trade-offs

- **Not compared with a framework by building both.** The numbers above are for this console only. The choice rests on having nothing to build, nothing from outside, and one place that decides access.
- **The screens are checked by hand in a browser, not by an automated browser test.** The tests cover serving, the rules for the files, and the logic. A screen that is drawn wrong is found by the walk-through, not by CI.
- **The page builds its elements itself**, so there is more code per screen than a framework would need, and the look is plain. The console is in English.
- **The score at the top of the case list is the same for thousands of cases.** The fraud in the public dataset this prototype is built on has one regular shape, so the model is certain about it (and right: 829 of 829 in the test part). Sorting and filtering let a person choose an order; they do not make the score more informative.
- **The ring graph uses a fixed layout** (links inside, customers around them, at most 60 customers). For a ring where every customer shares the same links, the lines cross heavily; selecting a link shows its lines only.
- **Timers stop when the browser suspends the page**, so a clear value can stay in a suspended tab past five minutes; it is removed when the tab runs again. The server never re-sends it.
- **The files are not compressed or cached** (`Cache-Control: no-store` on everything). That is 136 kB per load, acceptable on an internal network; a deployment behind a gateway would cache the static files by version.
- **A browser extension, or a person with the developer tools, sees what the person may see.** The console cannot protect a value from the person it was shown to; the audit row is the control there.

## Where in the code

- [src/riskcopilot/console/static/index.html](../../src/riskcopilot/console/static/index.html), [console.css](../../src/riskcopilot/console/static/console.css): the frame and all styling
- [src/riskcopilot/console/static/js/app.js](../../src/riskcopilot/console/static/js/app.js): login, navigation, which screens are offered
- [src/riskcopilot/console/static/js/api.js](../../src/riskcopilot/console/static/js/api.js): the only caller of the API; the console header; idempotency keys
- [src/riskcopilot/console/static/js/dom.js](../../src/riskcopilot/console/static/js/dom.js): elements from text only
- [src/riskcopilot/console/static/js/listing.js](../../src/riskcopilot/console/static/js/listing.js): the state of a list in the address; [reference.js](../../src/riskcopilot/console/static/js/reference.js): codes as words
- [src/riskcopilot/access/views.py](../../src/riskcopilot/access/views.py): `list_cases`, `case_summary`, `dispute_queue`, `dispute_summary`, `overview` (sorting, filters, counts)
- [src/riskcopilot/console/static/js/unmask.js](../../src/riskcopilot/console/static/js/unmask.js): `tokenChip`, `hideAll`
- [src/riskcopilot/console/static/js/cases.js](../../src/riskcopilot/console/static/js/cases.js), [rings.js](../../src/riskcopilot/console/static/js/rings.js), [ring_layout.js](../../src/riskcopilot/console/static/js/ring_layout.js), [disputes.js](../../src/riskcopilot/console/static/js/disputes.js), [actions.js](../../src/riskcopilot/console/static/js/actions.js), [chat.js](../../src/riskcopilot/console/static/js/chat.js), [audit.js](../../src/riskcopilot/console/static/js/audit.js): the screens
- [src/riskcopilot/api/main.py](../../src/riskcopilot/api/main.py): `/`, `/static`, the content security policy
- [src/riskcopilot/log_safety.py](../../src/riskcopilot/log_safety.py): the web server's log records
- [tests/console/test_console.py](../../tests/console/test_console.py): serving, the rules for the files, the routes the console calls
- [tests/console/](../../tests/console/): `format.test.mjs`, `listing.test.mjs`, `ring_layout.test.mjs`, `api.test.mjs`
