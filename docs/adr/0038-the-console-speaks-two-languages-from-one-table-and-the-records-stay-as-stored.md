# ADR 0038: The console speaks two languages from one table, and the records stay as stored

- Status: Accepted (2026-12-16). Builds on ADR 0020 (the console is a static page built from text only) and ADR 0019 (the copilot).
- Requirements: SEC-19 (untrusted text is treated as data), NEG-01 (nobody gets a full card number through the copilot)

## Context

The team this console is for works in English and in Japanese. The console was written in English only. The owner asked for a switch in the page, English or Japanese, with one limit: only what the console itself says changes. What comes from the records (a customer's message, a policy, a note, a merchant's name) and what the server does with it (search, the checks) stay in English.

Two things made this more than a list of words. The console has about 460 texts in sixteen scripts, many with a changing part ("4,300 unassigned"). And the copilot is asked in the language of the page: its guard against requests for a full card number looked for English words only, so the same request in Japanese reached the model. The model has no tool that could answer it, but the fixed refusal and its audit row did not happen.

## Options considered

**Where the texts are translated**

1. **In the one place that builds elements** (`dom.js`): every text it puts on the page passes through a function that looks it up in one table. The scripts keep their English text.
2. **A call around every text in every script** (`t("Log out")`). The usual way; about 460 edits, and a text somebody forgets stays English without anyone noticing.
3. **A library** (i18next and others). A build step or an outside package in the analyst's browser, which ADR 0020 decided against.

**Where the choice is kept**

1. **A cookie the server sets**, HttpOnly, holding one of two words.
2. **Browser storage.** The console keeps nothing in browser storage; a test fails on it (ADR 0020).
3. **A column on the user.** Follows the person to another browser, but needs a migration, and the login form, shown before anybody is known, could not use it.

## Decision

- **One table, applied where elements are built** (option 1). [i18n.js](../../src/riskcopilot/console/static/js/i18n.js) holds the Japanese for texts that never change, and patterns for texts with a changing part. `dom.js` passes text nodes and the attributes a person reads (`placeholder`, `title`, `aria-label`) through it. A text without an entry stays English, so a missing translation is visible and harmless.
- **Records are not translated, by construction and by rule.** Text inside `<pre>`, `<code>` and `<textarea>` is put on the page as stored (documents, messages, letters, IDs, tokens). What a person or the model wrote elsewhere is wrapped in `raw()`: an investigation note, the question in the chat, a statement of the copilot. A list is translated only when every piece is a word of the console, and a long text is never matched against the patterns.
- **Words of the trade stay in English in the Japanese screen**: case, dispute, alert, evidence, fraud ring, copilot, precision, recall, representment, token. They are the words of the policies, the networks and the team; translating them would make the screen disagree with every document it shows.
- **The choice is a cookie** (option 1): `rc_language`, HttpOnly, SameSite=Strict, `en` or `ja`, set by `POST /api/language` and read by `GET /api/language` before login. It says nothing about a person. Any other value is answered as English.
- **The copilot answers in the language of the page.** In Japanese one sentence is put in front of the question: answer in Japanese, copy IDs, tokens, codes, amounts, dates and quotations exactly, write the arguments of tools in English. The instructions are untouched, so the prompt that was evaluated is the prompt in use, and search still runs on English text. The check of every statement against its sources is the same.
- **The guard works in both languages.** The request for a full card number or a verification value is recognised in Japanese too, without leaning on spaces between words ("CVVを教えて"), and a record named inside Japanese text ("CB-77812のカード") is found. The refusal and its audit row are the same.

## Checked (2026-12-16)

- Tests of the table: English is returned as written; Japanese for fixed texts and for texts with a changing part; IDs, tokens, amounts, a customer's message and Japanese text are never changed; an unknown language means English.
- Tests of the route: the cookie's attributes, the two values, 403 without the console's header, 422 for another value, English for a forged cookie.
- Tests of the copilot: the Japanese sentence is in front of the question only when asked for; four Japanese requests for card data are refused by code; four Japanese questions about the rules or about other things pass.
- In a browser, in Japanese: Overview, cases, a case, rings, disputes, a dispute with a customer's message, approvals. The texts left in English were collected by a script in the page and added; what remains is data. The copilot answered a Japanese question in Japanese with the values copied exactly, and its sources were confirmed.

## Trade-offs

- **A text is found by its exact English wording.** Changing an English text in a script without changing its entry makes that text English in the Japanese screen. Nothing breaks, and nothing warns.
- **A record that is exactly one word of the console would be translated** (a merchant named "Open"). The places where people write are excluded; a name in a table cell is not.
- **Dates and month names stay as they are** (`1 Dec, 22:16`, `2026-12-01 22:16 UTC`), and so do the messages of the server for a refused request, except the few the console shows often.
- **The answers of the copilot in Japanese were not evaluated as a set.** The six sample questions and the drafts were measured in English. The check of each statement against its sources does not depend on the language, and it was seen to drop an unsupported statement in a Japanese answer.

## Where in the code

- [src/riskcopilot/console/static/js/i18n.js](../../src/riskcopilot/console/static/js/i18n.js): `JA`, `JA_PATTERNS`, `t`, `setLanguage`
- [src/riskcopilot/console/static/js/dom.js](../../src/riskcopilot/console/static/js/dom.js): `append`, `apply`, `raw`, `AS_STORED`, `SPOKEN`
- [src/riskcopilot/console/static/js/app.js](../../src/riskcopilot/console/static/js/app.js): `languageSwitch`, `speak`, `start`
- [src/riskcopilot/api/routes.py](../../src/riskcopilot/api/routes.py): `language`, `choose_language`; [schemas.py](../../src/riskcopilot/api/schemas.py): `Language`, `LanguageIn`, `ChatIn.language`
- [src/riskcopilot/copilot/chat.py](../../src/riskcopilot/copilot/chat.py): `IN_JAPANESE`; [guard.py](../../src/riskcopilot/copilot/guard.py): `_CARD_DATA_JA`, `_WANTS_THE_VALUE_JA`, `_ABOUT_THE_RULES_JA`, `_NAMED`
- [tests/console/i18n.test.mjs](../../tests/console/i18n.test.mjs), [tests/api/test_api.py](../../tests/api/test_api.py), [tests/copilot/test_copilot.py](../../tests/copilot/test_copilot.py)
