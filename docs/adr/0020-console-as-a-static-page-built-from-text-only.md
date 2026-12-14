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

## Measured (2026-12-14, full dataset, local)

| What | Result |
|---|---|
| Added dependencies and build steps | 0 and 0 (the image is unchanged except for 15 files in the package) |
| Size of the console | 15 files, 89 kB as written (28 kB compressed); 2,125 lines with comments in two languages |
| First load | 15 requests, all to this site, about 93 kB; page ready in 71 ms on the local machine |
| Requests to other sites | 0 (the policy would refuse them; a test fails on any outside address in the files) |
| Walk-through in a browser, by role | fraud analyst, approver, support agent, merchant user, compliance: every step as expected ([console-browser-check.md](../evidence/console-browser-check.md)) |
| Chat to executed action | "Place a payout hold on merchant M-20431" gave a draft (317,527.98 over 7 days, one approver); sent with a double click: one proposal; approved by another person; executed once and verified |
| Unmask | refused for a case not assigned to the analyst (recorded); shown after the case was taken, with a count-down from 4:59; gone after leaving the screen and coming back |
| What each role is offered | support agent: no dispute workbench, no approvals, notes hidden; merchant user: the dispute workbench with 50 disputes, all of its own merchant, another merchant's dispute refused; compliance: approvals (reading) and the audit log |
| Tests | 9 on serving and on the content of the files (one of them runs the 18 tests of the logic in Node); 4 of the 9 fail when a script is given `innerHTML`, browser storage, a call to an unknown route and a function without a comment |

A defect the real server showed and the tests had not: the log safety net removed the arguments of every log record, and the web server's formatters read them again, so each request printed a logging error instead of its access line. The server's records now keep their arguments, each redacted on its own ([log_safety.py](../../src/riskcopilot/log_safety.py)); a test formats an access line, a start-up line and a line with an email address with the server's own formatters.

## Trade-offs

- **Not compared with a framework by building both.** The numbers above are for this console only. The choice rests on having nothing to build, nothing from outside, and one place that decides access.
- **The screens are checked by hand in a browser, not by an automated browser test.** The tests cover serving, the rules for the files, and the logic. A screen that is drawn wrong is found by the walk-through, not by CI.
- **The page builds its elements itself**, so there is more code per screen than a framework would need, and the look is plain. The console is in English.
- **The ring graph uses a fixed layout** (links inside, customers around them, at most 60 customers). For a ring where every customer shares the same links, the lines cross heavily; selecting a link shows its lines only.
- **Timers stop when the browser suspends the page**, so a clear value can stay in a suspended tab past five minutes; it is removed when the tab runs again. The server never re-sends it.
- **The files are not compressed or cached** (`Cache-Control: no-store` on everything). That is about 93 kB per load, acceptable on an internal network; a deployment behind a gateway would cache the static files by version.
- **A browser extension, or a person with the developer tools, sees what the person may see.** The console cannot protect a value from the person it was shown to; the audit row is the control there.

## Where in the code

- [src/riskcopilot/console/static/index.html](../../src/riskcopilot/console/static/index.html), [console.css](../../src/riskcopilot/console/static/console.css): the frame and all styling
- [src/riskcopilot/console/static/js/app.js](../../src/riskcopilot/console/static/js/app.js): login, navigation, which screens are offered
- [src/riskcopilot/console/static/js/api.js](../../src/riskcopilot/console/static/js/api.js): the only caller of the API; the console header; idempotency keys
- [src/riskcopilot/console/static/js/dom.js](../../src/riskcopilot/console/static/js/dom.js): elements from text only
- [src/riskcopilot/console/static/js/unmask.js](../../src/riskcopilot/console/static/js/unmask.js): `tokenChip`, `hideAll`
- [src/riskcopilot/console/static/js/cases.js](../../src/riskcopilot/console/static/js/cases.js), [rings.js](../../src/riskcopilot/console/static/js/rings.js), [ring_layout.js](../../src/riskcopilot/console/static/js/ring_layout.js), [disputes.js](../../src/riskcopilot/console/static/js/disputes.js), [actions.js](../../src/riskcopilot/console/static/js/actions.js), [chat.js](../../src/riskcopilot/console/static/js/chat.js), [audit.js](../../src/riskcopilot/console/static/js/audit.js): the screens
- [src/riskcopilot/api/main.py](../../src/riskcopilot/api/main.py): `/`, `/static`, the content security policy
- [src/riskcopilot/log_safety.py](../../src/riskcopilot/log_safety.py): the web server's log records
- [tests/console/test_console.py](../../tests/console/test_console.py): serving, the rules for the files, the routes the console calls
- [tests/console/](../../tests/console/): `format.test.mjs`, `ring_layout.test.mjs`, `api.test.mjs`
