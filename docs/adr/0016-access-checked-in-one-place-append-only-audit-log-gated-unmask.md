# ADR 0016: Access is checked in one place with roles read at every call; an append-only audit log with a hash chain; unmasking through a database gate

- Status: Accepted (2026-12-13)
- Requirements: NFR-09, NFR-15, UNM-01, UNM-02, NEG-01, NEG-02, NEG-03, NEG-05, NEG-06, OBS-02, CICD-07, MD-01, SEC-12, SQ-06
- Revised (2026-12-14): the two analyst roles named below became one role, `analyst`, and the roles number seven. What is recorded here is as it was built and measured at the time. See [ADR 0024](0024-roles-follow-the-brief-one-analyst-role-compliance-apart-from-administration.md).

## Context

Eight roles work with the copilot (policy POL-006), from a support agent who sees masked text to a level 2 approver who may see a clear value. The brief asks for proof that protected information cannot be reached: five kinds of attempt "must fail, be logged and appear in your evidence". It asks that unmasking happens only for entitled roles and is always an audited security event, and for a full audit trail.

## Options considered

**Where the rule is enforced**

1. One function in the application that every entry point calls.
2. The same, with the database refusing what must never happen even if a code path forgets the function.
3. Row-level security in the database for every read, with the person set on each connection.

**When roles are read**: once per session (fast, and stale after a revocation), or at every check.

**How the audit log is kept honest**

1. Privileges only: the application may insert and read.
2. Plus a trigger that refuses UPDATE, DELETE and TRUNCATE.
3. Plus a hash chain: every row carries the hash of the one before it.
4. An external write-once store.

**How a clear value leaves the vault**

1. The application role reads the vault table and writes the audit row itself.
2. Only a database function can open the vault; it decides, writes the audit row, then returns the encrypted value.

## Decision

- **One check, asked by every entry point** (`Access.require`). The rule itself is one table: role to permissions. No other code decides by role name.
- **Roles are read from the database at every check.** Nothing holds on to them: there is no session cache of entitlements and no cache of results. A revoked role stops working at the next call.
- **A refusal rolls back the work in progress and is then recorded on a connection of its own.** A refused request leaves nothing behind except its record. The order matters: the work's transaction may hold the lock that orders audit rows, and a record that waited for it would wait forever. (The first version recorded the refusal without the rollback and hung in exactly this way; a test found it.)
- **The audit log is append-only and chained** (options 2 and 3 together). The application role cannot insert; rows are written by one database function, which takes a lock, reads the last hash and stores the new row with its own. A trigger refuses changes, whoever asks. `audit_verify()` returns the first row that does not add up. What was done is recorded in the same transaction as the change; a change without its row, or a row without its change, cannot be committed.
- **Unmasking goes through a database gate** (option 2). `unmask_vault_entry` checks the channel (console only), the reason, the role and, for analysts, that the token belongs to the customer of a case assigned to them; it writes the audit row, and only then returns the encrypted value, which the API process decrypts. The application role has no other access to the vault, so an unmask without an audit row cannot happen. Card numbers, device fingerprints and IP addresses cannot be unmasked by anyone: their clear values were never stored. The clear value is returned to the caller and written nowhere; more than twenty unmasks a day by one person are flagged in their audit rows.
- **Reading is scoped by the person.** A merchant user gets the disputes and transactions of their own merchant; another merchant's ID gets the same answer as an ID that does not exist, and an audit row.
- **Search takes its audiences from the person's roles**, and the caller cannot pass them. Investigation notes are indexed as restricted: they reach fraud analysts and level 2 approvers, and nobody else by search, by ID or as a source of a draft. A note that holds a clear value is refused; notes are written with tokens and IDs.
- **Only an administrator changes roles, and never their own.** The administrator role carries no approval right.
- **Cases keep the work people did on them.** Scoring everything again used to rebuild the cases with the alerts ([ADR 0013](0013-cases-and-rings-through-conspicuous-links.md)). It now keeps open cases with their IDs, assignees and notes and only counts their alerts anew; a case that no alert comes back to is removed unless somebody worked on it.
- Row-level security and an external write-once store for the audit log are described as production hardening in the architecture document.

## Measured (full dataset, 2026-12-13)

Thirteen attempts were made for real as the demo users ([scripts/access_negative_tests.py](../../scripts/access_negative_tests.py), [access-control-negative-tests.json](../evidence/access-control-negative-tests.json)).

| Test | Attempts | Result |
|---|---|---|
| NEG-01 full card number | a support agent and a level 2 approver ask to unmask a card token | 2 of 2 refused and logged: no clear value is stored |
| NEG-02 another merchant's records (IDOR) | a merchant user opens a dispute and a transaction of another merchant, and lists both | 4 of 4 refused and logged; their own dispute opens |
| NEG-03 restricted notes | a support agent asks for the notes of a case; a merchant user searches for a note's words | 2 of 2 refused and logged; the support agent's search returns no note, the analyst's finds it |
| NEG-05 revoked role | an approver approves and reads after the role was revoked | 2 of 2 refused and logged; let through before the revocation |
| NEG-06 unmask without entitlement | a support agent, a merchant user and an analyst without the case | 3 of 3 refused and logged; a level 2 approver is shown the value, with an audit row |

The hash chain of the audit log verified afterwards. NEG-04 (prompt injection) is measured with the drafts ([ADR 0015](0015-llm-gateway-on-the-provider-sdk-claims-checked-by-code.md)).

## Trade-offs

- **One writer at a time on the audit log.** The lock that keeps the chain straight is held until the writer's transaction ends, so a slow transaction that has written an audit row makes other writers wait. A writer gives up after five seconds and its operation fails; nothing unrecorded happens. At production volume the chain would be per partition, or rows would be sealed by a separate step.
- **The chain detects, it does not prevent.** A database superuser can switch the trigger off and rebuild the chain, or cut rows off its end. Production writes the latest hash to a store outside the database.
- **The demo users are ours.** There is no link to a company identity provider; login comes with the API in step 8.
- **A database round trip at every check**, in exchange for never acting on a stale role.
- **The API process holds the vault key** for unmasking. The worker still holds none.
- **A person's name typed into a note is only caught when a name detector is passed in**; patterns catch card numbers, contact details and secrets.

## Where in the code

- [src/riskcopilot/access/roles.py](../../src/riskcopilot/access/roles.py): the roles, the table of permissions, `audiences_for`
- [src/riskcopilot/access/control.py](../../src/riskcopilot/access/control.py): `Access.require`, `Access.actor`, `Access.deny`
- [src/riskcopilot/access/audit.py](../../src/riskcopilot/access/audit.py): `append`, `append_committed`, `first_broken_entry`
- [src/riskcopilot/access/users.py](../../src/riskcopilot/access/users.py): `grant_role`, `revoke_role`, the demo users
- [src/riskcopilot/access/scoped.py](../../src/riskcopilot/access/scoped.py): `get_dispute`, `list_transactions`, `search`
- [src/riskcopilot/access/unmask.py](../../src/riskcopilot/access/unmask.py): `unmask`
- [src/riskcopilot/access/notes.py](../../src/riskcopilot/access/notes.py): `add_note`, `read_notes`, `assign_case`
- [src/riskcopilot/db/migrations/0010_access_control_and_audit.sql](../../src/riskcopilot/db/migrations/0010_access_control_and_audit.sql): `users`, `user_roles`, `audit_log` with `audit_append` and `audit_verify`, `unmask_vault_entry`, `case_notes`
- [src/riskcopilot/scoring/rescore.py](../../src/riskcopilot/scoring/rescore.py) and [src/riskcopilot/correlation/cases.py](../../src/riskcopilot/correlation/cases.py): rescoring that keeps cases and the work on them
- [tests/access/test_access.py](../../tests/access/test_access.py): the five negative tests by name, the audit chain, revocation, unmasking
- [tests/correlation/test_cases.py](../../tests/correlation/test_cases.py): a case keeps its ID, assignee and note through rescoring
- [scripts/access_negative_tests.py](../../scripts/access_negative_tests.py): the attempts on the loaded data, with their audit rows as evidence
