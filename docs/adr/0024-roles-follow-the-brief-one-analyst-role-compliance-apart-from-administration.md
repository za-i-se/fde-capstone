# ADR 0024: The roles follow the people the brief names: one analyst role; compliance is kept apart from administration

- Status: Accepted (2026-12-14). Replaces the two analyst roles of ADR 0016 and ADR 0017.
- Requirements: NFR-09 (RBAC), NEG-01 to NEG-06, UNM-01, PRIV-05 to PRIV-10, A-04

## Context

The brief names these people: a "support agent" (who asks for a full card number and must be refused), a "merchant user" (who must not open another merchant's records), an "authorised approver" and a "second approver", and "analysts". It asks for role-based access, for unmasking "for entitled roles", and for access to end when "a user's role is revoked". It does not list the roles.

The first design (ADR 0016, assumption A-04) had eight roles and split the analysts in two: a fraud analyst who investigates alerts and rings, writes investigation notes and proposes holds and blocks, and a dispute analyst who works disputes and proposes refunds and representments. The reasons given were the restricted investigation notes (NEG-03), the check of authorisation "against the action type and amount", and least privilege.

On review with the project owner those reasons did not hold up against the brief's own words:

- "Analysts jump between transaction tables, device and IP logs, network chargeback files, merchant evidence PDFs, customer complaint emails and internal policy documents." The brief describes one group that does both kinds of work. Its scale figure is "300 concurrent analysts", again one group.
- NEG-03 asks that restricted notes cannot be retrieved "through similar-case lists, summaries or citations". It does not say from whom. Keeping them from support agents and merchant users meets it.
- "Authorisation is validated against the action type and amount" is about the approver (one approver or two), not about who may propose.
- The work is connected: the brief asks that "a confirmed fraud case updates related disputes automatically". With two roles, the analyst who contests a "fraud" chargeback could not read the investigation notes of that very case.

## Options considered

**Analysts**: two roles (as built); two roles with every analyst holding both; or one role.

**Compliance and administration**: one role that manages users and reads the audit log; or two roles.

## Decision

- **One role, `analyst`.** It holds what the two held together: reading cases, disputes and transactions; search and the copilot; taking cases; reading and writing investigation notes; proposing all four kinds of action (payout hold, block, refund, representment); and unmasking the contact details of a customer on a case assigned to them.
- **What does not change.** Nobody approves their own proposal. An analyst approves nothing. Support agents and merchant users do not see investigation notes by any route. The two approver levels.
- **Seven roles**: support agent, analyst, approver level 1, approver level 2, merchant user, administrator, compliance.
- **Compliance stays apart from administration.** The administrator gives and takes roles and sees neither business data nor the audit log. Compliance reads the audit log and the list of privileged actions and changes nothing. If one role did both, the person who can hand out a role would be the person who reviews the record of it. This is the same rule as "the requester cannot self-approve", applied to access itself. Neither role is named by the brief; both follow from its requirements on role revocation and on a full audit trail.
- **The change is made by a migration** ([0014](../../src/riskcopilot/db/migrations/0014_one_analyst_role.sql)), not by editing the earlier ones. People who held either old role, or both, hold `analyst` afterwards; each change is an audit row.
- **The demo users are renamed** to `u-analyst-1` to `u-analyst-3`. In a database that already had the old demo users, those keep their history and lose their role.
- **The policies say the same.** POL-006 (segregation of duties) lists the seven roles in version 3.0; three more policies say "an analyst" in their rules where they named one of the two, and the "Applies to" lines of the others say "Analysts".
- **A revised policy now replaces its text at ingestion.** Until this change a policy sent again was ignored like any duplicate, so the new POL-006 would not have reached search. A policy's title, text and date are replaced when they differ; evidence and complaints are still never overwritten ([repository.py](../../src/riskcopilot/db/repository.py)).

## Checked (2026-12-14)

- The tests of access, actions, API and copilot pass with the one role; the refused attempts now use the people who are still refused (a support agent, an approver, compliance, a merchant user).
- A test puts a database back into the state before the migration, with three people holding the old roles, and runs the migration: one `analyst` row each, four audit rows, and the old names refused afterwards.
- On the development database: 14 policies updated, 4 chunks changed and written to the vector index again; the audit log's hash chain still verifies.

## Added on 2026-12-16: the administrator has a screen, and the merchant role stays apart

Found by logging in as the administrator on the deployed console: the answer was "No screen of this console belongs to your role." The role was right (it holds `manage_users` and nothing else), but its work could only be done from a command line.

- **A screen "Users" for the administrator**: everyone with their roles, whether they belong to a merchant, whether their login is active, and a table of what each role allows. A role is given or taken away there. The screen shows no case, dispute, payment or audit row, because the role may read none of them.
- **Three routes, no new rule about who may**: `GET /api/users`, `POST /api/users/{id}/roles` and `POST /api/users/{id}/roles/revoke` call the functions that existed (`grant_role`, `revoke_role`). Only an administrator, never their own roles, every change and every refusal in the audit log, and the change holds from the other person's next request because roles are read at every check.
- **One new rule: the merchant role and the staff roles never meet in one person.** A person tied to a merchant can hold `merchant_user` only, and staff cannot hold it. Without it, one click on this screen would let a merchant user read every merchant's cases. The screen offers only the roles that fit; the server refuses the others (403, recorded).
- **Taking a role away asks once more.** The button is small, one click was enough, and the person loses access at their next request.
- **Checked**: tests for the list (administrator only), for giving and removing a role through the API with the other person's open session, for the administrator's own roles (403), an unknown role (422), a person who does not exist (404) and the wrong kind of person (403); and in a browser, giving and removing a role with the two audit rows.

## Trade-offs

- **Wider access than before.** Every analyst now reads investigation notes and may propose every kind of action. An organisation that wants its dispute team kept away from fraud investigations cannot express that with these roles; it would need the two roles back, or a separate permission for the notes.
- **The split is gone from the code, not kept as an option.** Giving every analyst both old roles would have been a thirty-minute change and would have kept the option. The owner chose one role, because a distinction nobody uses is a thing to explain and to get wrong.
- **The prompts were not changed.** The instructions to the model still say it helps "fraud analysts, dispute analysts", and a drafted letter still ends "for review by a dispute analyst". Both describe a person's work, not a role in the system. Changing them would change the prompt hashes and make the evaluations of the drafts and the sample questions stale.
- **Old demo users stay in a database that had them**, without a role. A fresh database has only the new ones.
- **Earlier ADRs and evidence still say "fraud analyst" and "dispute analyst"** where they record what was built and run at the time. ADR 0016 and ADR 0017 carry a note that points here.

## Where in the code

- [src/riskcopilot/access/roles.py](../../src/riskcopilot/access/roles.py): `ANALYST`, `ROLES`, `PERMISSIONS`, `_AUDIENCES`
- [src/riskcopilot/db/migrations/0014_one_analyst_role.sql](../../src/riskcopilot/db/migrations/0014_one_analyst_role.sql): the role names and `unmask_vault_entry`
- [src/riskcopilot/access/users.py](../../src/riskcopilot/access/users.py): `DEMO_USERS`, `grant_role`, `revoke_role`, `list_users`
- [src/riskcopilot/api/routes.py](../../src/riskcopilot/api/routes.py): `people`, `grant`, `revoke`; [src/riskcopilot/console/static/js/users.js](../../src/riskcopilot/console/static/js/users.js): the screen
- [src/riskcopilot/db/repository.py](../../src/riskcopilot/db/repository.py): `UPDATES`, `store`
- [datagen/policies/POL-006-segregation-of-duties.md](../../datagen/policies/POL-006-segregation-of-duties.md), and POL-003, POL-009 and POL-017
- [tests/access/test_access.py](../../tests/access/test_access.py), [tests/actions/test_actions.py](../../tests/actions/test_actions.py), [tests/api/test_api.py](../../tests/api/test_api.py), [tests/db/test_database.py](../../tests/db/test_database.py)
