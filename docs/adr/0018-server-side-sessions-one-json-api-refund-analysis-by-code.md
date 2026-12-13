# ADR 0018: Server-side sessions; one JSON API in front of functions that act "as" a person; the cause of a refund spike is counted, not guessed

- Status: Accepted (2026-12-14)
- Requirements: API-01, API-02, NEG-01, NEG-02, NEG-05, UNM-01, SQ-03, MRM-01, SEC-12

## Context

Up to step 7 everything ran from the command line and trusted the user ID it was given. Step 8 puts a login, an HTTP API, a chat and a console in front of it. The brief asks that the access-control negative tests fail "through the copilot or API", including "access through cached results or open sessions after a user's role is revoked", for APIs "with input validation and idempotency keys", and for an answer to "Why did merchant M-20431's refund rate triple this week, and is it fraud, an operational issue or abuse?".

## Options considered

**Who is asking (login)**

1. A server-side session: a random value in a cookie, its hash and expiry in the database.
2. A signed token (JWT) that carries the user and the roles.
3. An external identity provider (OIDC).

**Where the rules live once there is an API**: in the routes (each route checks roles); or in the functions the routes call, which already take a user ID and check at every call.

**What the console talks to**: one JSON API; or server-rendered HTML pages beside a JSON API.

**Who decides why a refund rate jumped**: the language model, from numbers it is shown; or code that counts in the order the policy prescribes, with the model only wording the result.

## Decision

- **Server-side sessions** (option 1). `login` checks a scrypt hash and stores the SHA-256 of a random token; the browser gets the token in an `HttpOnly`, `SameSite=Strict` cookie. A session ends on logout, after 30 minutes without a request, after 8 hours, or when the user is deactivated. Five wrong passwords for one user within 15 minutes lock that user's login for the rest of the 15 minutes. Logins, refused logins and logouts are audit rows. A signed token cannot be withdrawn before it expires, and roles inside a token would contradict the rule of step 7 that roles are read at every check.
- **A session says who is asking and nothing more.** The routes pass the user ID to the functions of steps 6 and 7; what the person may do is decided there, from the roles in the database, at every call. So a revoked role stops working at the next request although the session stays open (NEG-05), and no route contains an access rule.
- **One JSON API** (FastAPI). Each route finds out who is asking, takes the input in a checked shape, calls one function "as" that person and commits. Input is validated by pydantic models with length limits and patterns; unknown fields are refused. A refused request names the wrong fields and never repeats what was sent. An unexpected error answers with a reference number; the details go to the redacted log.
- **Requests that change something need a header only our own page sends** (`X-Requested-With`), on top of `SameSite=Strict`, against cross-site requests. No answer of the API may be cached, and the content security policy lets pages load scripts from this site only.
- **Proposals take an `Idempotency-Key` header**, which becomes the idempotency key of step 7b.
- **Unmasking has one route, for the console.** The decision and its audit row are still made by the database function of step 7a. The copilot will have no tool for it.
- **The API's database role cannot change passwords, a user's merchant or a session's owner.** Passwords are set by the owner role from the command line. The demo users share one password that `make setup` generates into `.env`.
- **The cause of a refund spike is counted by code** (`monitoring/merchants.py`), in the order of policy POL-015: first the rate of the last 7 days against the rate before (above the review threshold when it at least doubled with 20 or more refunds), then the cause: *fraud* when 30% or more of the refunds of the last 30 days went to customers of a fraud ring, *refund abuse* when 30% or more went to customers with 4 or more refunds at this merchant (POL-016), *operational issue* when the rate jumped and at least 80% of the refunds went to different customers, otherwise *unclear*. The answer carries the numbers behind it. The window, the ratio, the minimum and "4 in 30 days" are the policies' numbers, kept equal by a test; the shares (30%, 80%) are our assumptions.

## Measured (full dataset, 2026-12-14)

| What | Result |
|---|---|
| Negative tests, now also through the API with a session cookie ([access-control-negative-tests.json](../evidence/access-control-negative-tests.json)) | 16 of 16 attempts refused and logged, 3 of them over HTTP: a support agent asking `/api/unmask` for a card number, a merchant user changing the ID in `/api/disputes/{id}`, an approver using a session that was open when the role was revoked |
| Another merchant's dispute against one that does not exist | the same status and the same body |
| Refund analysis on all 500 merchants ([merchant-monitoring.json](../evidence/merchant-monitoring.json)) | both planted merchants found with the planted cause; 0 of 498 ordinary merchants flagged |
| M-20431 (sample question 3) | 54 refunds on 254 card payments in the last 7 days against 73 on 967 before: rate 0.213 against 0.075, 2.82 times; 52 different customers, none in a ring, none with repeated refunds; 19 of them complained about a delivery: operational issue |

The refund counts equal what the data generator measured for that merchant.

## Trade-offs

- **One database read per request** to find the session, and another for the roles at each check.
- **The lock on failed logins can be used against a person**: five wrong passwords by anyone lock that user out for up to 15 minutes. The alternative, no limit on guessing, is worse.
- **The demo users share one password.** It is a convenience of the demonstration; production connects an identity provider and has no passwords of its own.
- **The shares that separate the causes are assumptions** tested on two planted merchants, one of each kind. There is no planted merchant whose refunds come from a fraud ring, so that branch is covered by reasoning and not by data. The dataset's spike is 2.8 times, not the "triple" of the brief's wording.
- **Only the refund rate is analysed.** Decline and chargeback ratios (MRM-01) are not; the target for that requirement is `Partial`.
- **The name detector on notes is a statistical model.** Tokens and record IDs are taken out before it looks, because it took some of them for names. It still misses some names (a first name on its own, in our trials) and may refuse a note that holds none; the message tells the analyst to use the token or the ID.
- **The container image does not run the API against the database yet**; the API is started from the command line. Wiring the image comes with the deployment (P1).

## Where in the code

- [src/riskcopilot/access/sessions.py](../../src/riskcopilot/access/sessions.py): `login`, `user_of`, `logout`, `hash_password`
- [src/riskcopilot/db/migrations/0012_sessions.sql](../../src/riskcopilot/db/migrations/0012_sessions.sql): `sessions`, `users.password_hash`, the narrowed grants
- [src/riskcopilot/api/routes.py](../../src/riskcopilot/api/routes.py): the routes, `user` (the session), `from_console` (the header)
- [src/riskcopilot/api/schemas.py](../../src/riskcopilot/api/schemas.py): the shapes of the input
- [src/riskcopilot/api/main.py](../../src/riskcopilot/api/main.py): the error answers and the security headers
- [src/riskcopilot/api/services.py](../../src/riskcopilot/api/services.py): the shared parts (pool, access check, workflow, search, model)
- [src/riskcopilot/access/views.py](../../src/riskcopilot/access/views.py): what a person sees: cases, rings as graphs, disputes, merchants
- [src/riskcopilot/monitoring/merchants.py](../../src/riskcopilot/monitoring/merchants.py): `refund_analysis`, `profile`
- [tests/api/test_api.py](../../tests/api/test_api.py): login and sessions, NEG-01, NEG-02 and NEG-05 over HTTP, validation, the action workflow through the API
- [tests/monitoring/test_merchants.py](../../tests/monitoring/test_merchants.py), [training/merchant_monitoring.py](../../training/merchant_monitoring.py): the analysis against the labels
- [scripts/access_negative_tests.py](../../scripts/access_negative_tests.py): the attempts on the loaded data, now also over HTTP
