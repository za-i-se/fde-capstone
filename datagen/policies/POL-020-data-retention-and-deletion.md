# Data Retention and Deletion
Policy ID: POL-020
Version: 1.6
Effective from: 2026-01-10
Owner: Data Protection Office
Applies to: All systems that store customer or merchant data

## Principle
Data is kept as long as a stated purpose needs it and no longer. Each store has an owner who is responsible for deleting what has expired.

## Retention periods
- Transactions and settlement records: {transaction_retention_years} years.
- Audit records of privileged actions and security events: {audit_retention_years} years.
- Disputes and their evidence: {audit_retention_years} years after the dispute is closed.
- Complaints and emails: {complaint_retention_years} years after the complaint is closed.
- Application logs, including device and gateway logs: {log_retention_days} days.
- Card verification values: not stored at all (POL-007).

## Location
Payment data of customers in India is stored in India. Copies for backup and recovery follow the same rule.

## Deletion
When a period ends, the record is deleted from the primary store, the search index, the vector store, caches and backups within the next backup cycle. The token vault entry of a value is deleted when no remaining record refers to it. After that, the token can no longer be unmasked.

## Requests from customers
A customer may ask what data we hold about them and may ask for correction or deletion. Deletion is refused only where a law or an open dispute requires the data to be kept, and the customer is told the reason.

## Test and demonstration data
Test, staging and demonstration environments hold synthetic or public data only. Production data is never copied into them.
