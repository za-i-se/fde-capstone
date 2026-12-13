# Audit Logging and Security Events
Policy ID: POL-019
Version: 2.2
Effective from: 2026-02-01
Owner: Information Security
Applies to: All systems of the risk platform

## What is logged
- Every request, approval, rejection, execution, verification and reversal of a privileged action, with the person, the time, the action, the amount and the reason.
- Every access that was denied, with the person, the resource and the rule that denied it.
- Every unmask and every refused unmask (POL-009).
- Every time protected data or a secret was detected and removed, counted by kind and source.
- Every attempt by a text to give instructions to an assistant (POL-011).

## What is never logged
Clear personal data, card data, secrets, and the text of prompts and model answers. A log line refers to a record by its ID or its token.

## Integrity
Audit records are written once and never changed or deleted by the application. A correction is a new record that refers to the old one. The audit log is stored separately from application logs, and only Compliance and Information Security can read all of it.

## Retention
Application logs are kept for {log_retention_days} days. Audit records are kept for {audit_retention_years} years (POL-020).

## Use
Security events are reviewed every working day. A denied access or a refused approval by the same person three times in a day is followed up with that person's manager.
