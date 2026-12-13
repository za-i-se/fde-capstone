# Dispute Response Deadlines and Escalation
Policy ID: POL-002
Version: 2.2
Effective from: 2026-04-01
Owner: Dispute Operations
Applies to: Dispute analysts, team leads

## Purpose
Card networks close a dispute in the cardholder's favour when the response arrives late. This policy sets how deadlines are tracked and when a dispute is escalated.

## Deadlines
The deadline of a dispute is set by the network file that reports it. Where the file gives no deadline, it is the notification date plus the days to respond of the dispute category in POL-001. All deadlines are stored in UTC. A network that reports local time is converted at ingestion, and the original value is kept.

## Work order
- Open disputes are worked in order of their deadline, earliest first.
- A dispute with {dispute_escalation_hours} hours or less to its deadline is escalated to the team lead and shown at the top of the queue.
- A dispute whose deadline has passed is marked overdue. It is not answered. The team lead records the reason and the loss.
- A dispute is never closed by the system on its own. Only an analyst changes its status.

## Duplicate notifications
Networks sometimes send the same dispute twice. A notification with a dispute ID that already exists updates the existing dispute and never creates a second one.

## Reporting
The weekly report shows the number of disputes received, answered in time, overdue, won and lost, and the win rate by dispute category and by merchant.
