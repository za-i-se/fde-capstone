# Segregation of Duties and Approver Entitlements
Policy ID: POL-006
Version: 2.0
Effective from: 2026-07-01
Owner: Compliance
Applies to: All staff with access to the risk console

## Roles
- Support agent: reads cases and customer messages with personal data masked. Cannot propose privileged actions.
- Fraud analyst: investigates alerts and rings, and proposes holds and blocks.
- Dispute analyst: works disputes, issues refunds within the limit of POL-003 and proposes larger ones.
- Approver level 1: approves requests within the single-approver limits.
- Approver level 2: approves any request and is required as one of the two approvers of a high-impact action.
- Merchant user: sees only the disputes and transactions of their own merchant.
- Administrator: manages users and roles. An administrator role does not include approval rights.

## Rules
- Nobody approves a request that they made. This holds even when the person has an approver role.
- The two approvers of a high-impact action are two different people.
- The right to approve is checked against the type of the action and its amount at the moment of approval, not when the request was created.
- An approval attempt by a person without the right is rejected and written to the audit log as a security event.

## The life of a privileged action
A privileged action is proposed, then approved or rejected, then executed, then verified. An executed action may later be reversed. The system refuses any other order of steps, and an action that was approved once cannot be executed twice.

## Reviews
Role assignments are reviewed every quarter by Compliance. A person who changes teams loses the roles of the old team on the day of the change.
