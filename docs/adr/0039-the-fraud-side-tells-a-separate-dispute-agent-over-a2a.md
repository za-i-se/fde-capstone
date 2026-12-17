# ADR 0039: The fraud side tells a separate dispute agent over A2A when a case is confirmed as fraud

- Status: Accepted (2026-12-16). Builds on ADR 0019 (the copilot), ADR 0021 (cases), ADR 0024 (dispute evidence and drafting) and ADR 0036 (staging on Azure Container Apps).
- Requirements: AGT-02 (agent-to-agent communication between the fraud and dispute agents), AGT-01 in part (two agents, one shared case context), SEC-19 (what arrives from outside is data)

## Context

The brief asks that a confirmed fraud case update related disputes automatically, through communication between a fraud agent and a dispute agent. Until now the two sides met only in the database: an analyst who closed a case as fraud and an analyst who drafted a representment for the same customer's chargeback never saw each other's work. The worst result is a letter to the network that says "the cardholder made this payment" about a payment our own team has just confirmed as fraud.

The course taught A2A (Agent2Agent, an open protocol: an agent publishes an Agent Card that says what it can do and where, and other agents send it messages as JSON-RPC 2.0 over HTTP and get back a Task with a state and its results). The owner asked for the two sides to be separate services that speak this protocol, not two functions in one process.

## Options considered

1. **A function call inside the API** (close the case, then update the disputes in the same code). Simplest and already transactional, but there is no second agent and nothing to show of agent-to-agent communication; the requirement would stay "designed only".
2. **A message on the stream (Redpanda)** that a dispute worker reads. Reliable and already running, but a private format: no card, no task, no answer that says what was done.
3. **A2A between the API and a separate dispute agent, with an outbox.** The dispute agent is its own service with its own card; the fraud side writes the message in the same transaction as the closed case and a sender delivers it. More moving parts, but each part is small and each can be checked on its own.
4. **MCP** (Model Context Protocol). MCP connects a model to tools and data; it is the right shape for "a copilot calls tools", which this project already does through its own tool list behind the gateway (ADR 0019). It is not a protocol between two agents, so it does not answer AGT-02. MCP was not added: the copilot's tools are in the same process, and a second protocol for the same calls would add a server to protect and nothing the analyst sees.

## Decision

Option 3.

- **The dispute agent** (`riskcopilot.agents.dispute_agent`) is a separate FastAPI service. It serves `/.well-known/agent-card.json`: one skill, `fraud_confirmed`, the address of its `/a2a` endpoint, and bearer authentication. The card is signed (JWS, EdDSA over the canonical JSON) with the agent's private key; the fraud side holds only the public key.
- **`/a2a`** accepts only `message/send` with a valid token (compared in constant time); without one it answers 401 and writes a refused row to the audit log. Wrong method or wrong skill are JSON-RPC errors (-32601, -32602). The message's ID is the task's ID, so a message sent twice is the same task.
- **The agent believes the database, not the message.** It records a finding only if the case exists and is closed as fraud, and only for open disputes of the case's own customer; transactions of other customers in the message are counted as ignored. A case not closed as fraud gives a failed task and no record.
- **What it records**: one row per dispute and case in `dispute_findings`, with the advice: `do_not_contest` for a dispute with a fraud reason code (the network's code says "not authorised" and we agree), `note` for the others. Each new row has an audit row. The dispute's status is not changed: it follows the network (open, responded, won, lost), and accepting a chargeback is a person's decision.
- **The agent's own judgement, with the model.** For a dispute whose reason is not fraud (advice `note`), what the confirmed fraud means is a question of reading: is the disputed payment one of the fraudulent ones, does the merchant's evidence still stand? After it has answered the fraud side, the agent gives the model the dispute's sources (the same as a draft gets, with hybrid search for policy) and our record of the fraud case (case, who closed it and when, the customer's payments by ID, amount, time and merchant; nothing that names the customer), and asks for two to four claims with sources and one suggestion: `accept`, `contest` or `review`. Each claim is checked against its sources as a draft's claims are; a claim that does not match is dropped, and with none left there is no judgement. Without a model the finding records why. At most five disputes are judged per message. The suggestion is shown on the dispute and changes nothing by itself.
- **What follows from it**: the dispute screen shows "From the fraud side" with the case, who confirmed it and the advice. The work list of disputes marks such a row with the same words (red when the advice is `do_not_contest`) and can be narrowed to those rows; a merchant user's own list says nothing of it. Drafting a representment for a dispute with `do_not_contest` asks no model and answers `not_contested` with the case number.
- **The fraud side** writes the message to `a2a_outbox` in the same transaction that closes the case: both exist or neither does. A thread in the API sends what waits every five seconds: it reads the card, checks the signature and that the card sends work to the configured address, then sends `message/send` with the token and stores the task's state and result. An agent that is away, or a card that does not check out, leaves the message pending; after ten attempts it is failed and the case screen shows it.
- **Nothing personal travels**: the message holds the case ID, transaction IDs, the analyst's user ID and a time. No name, card, token or text.

## Checked (2026-12-16)

- Tests, both services running for real (the dispute agent through a test client, only the network replaced): the card checks out, and does not with another address, without its skill, with another key or without a signature; 401 without or with a wrong token, recorded; other method and skill are JSON-RPC errors; closing a case as fraud writes the message, the sender delivers it, findings are recorded once and a second send records nothing new; the message has only the five keys and no sensitive shape; the fraud dispute is then `not_contested` and the model was not asked; a tampered card sends nothing; an agent that is away is retried and the message is failed after ten attempts; a case not closed as fraud gives a failed task and no record.
- Tests of the judgement: the model receives our record of the fraud case beside the dispute's documents and no sensitive shape; a claim its source supports is kept and a claim with an invented amount is dropped; the suggestion is stored and returned with the finding; the dispute stays open; an audit row is written. With the model failing, the task is still completed and the finding says why there is no judgement.
- Locally with the real model: case 2281 closed as fraud; for dispute CB-67295 (goods not received) the agent suggested `accept`, with two claims that both matched their sources: the disputed payment T-0022574 is one of the payments confirmed as fraud.
- Locally, through the real API and console: case 2280 closed as fraud by u-analyst-1; the task was completed four seconds later and told two disputes (one `do_not_contest`, one `note`); the dispute shows the finding; "Draft the representment" answered "Not contested: case 2280 confirmed this payment as fraud".

## Trade-offs

- **The suggestion is a model's reading.** The check proves that what a claim names (IDs, amounts, dates) is in its source, not that the suggestion follows from the claims. It is shown as a suggestion, and the rule for fraud disputes does not depend on it.
- **The judgement was not evaluated as a set.** It was checked by tests with a model that invents a number, and on real disputes locally; the representment drafts have the measured evaluation (ADR 0024).
- **The fraud side is an A2A client, not an agent of its own.** It has no Agent Card and makes no decision: the analyst closes the case. The rules that decide money stay fixed and testable: a fraud dispute is not contested whatever the model says. The model is used where reading is needed: the dispute agent's judgement on the other disputes, the copilot, the draft letters.
- **One skill, one direction.** The dispute agent does not call back, and the other agents the brief names (ring investigation, merchant risk) are not separate services. The card and the outbox are the pattern for adding them.
- **The token and the signing key are shared secrets** in Key Vault, rotated by hand. A production system would use workload identity between the two services.
- **Up to five seconds of delay** between closing the case and the finding. The analyst on the dispute side sees it at the next refresh.
- **A finding is not withdrawn** if a case is later reopened; cases cannot be reopened in this version.
- **The outbox has no screen of its own**; a failed message shows on its case only.

## Where in the code

- [src/riskcopilot/agents/card.py](../../src/riskcopilot/agents/card.py): `card_for`, `sign`, `verified`, `canonical`
- [src/riskcopilot/agents/dispute_agent.py](../../src/riskcopilot/agents/dispute_agent.py): `create_app`, `agent_card`, `a2a`
- [src/riskcopilot/agents/findings.py](../../src/riskcopilot/agents/findings.py): `FraudConfirmed`, `record`, `findings_of`
- [src/riskcopilot/agents/assessment.py](../../src/riskcopilot/agents/assessment.py): `INSTRUCTIONS`, `Assessment`, `fraud_case_record`, `assess`, `assess_all`
- [src/riskcopilot/agents/outbox.py](../../src/riskcopilot/agents/outbox.py): `enqueue`, `deliver`, `MAX_ATTEMPTS`
- [src/riskcopilot/access/notes.py](../../src/riskcopilot/access/notes.py): `close_case` (enqueue in the same transaction); [api/main.py](../../src/riskcopilot/api/main.py): `start_sender`
- [src/riskcopilot/disputes/drafting.py](../../src/riskcopilot/disputes/drafting.py): `NOT_CONTESTED`, `draft_representment`
- [src/riskcopilot/access/views.py](../../src/riskcopilot/access/views.py): `_fraud_side`, `dispute_queue`, `dispute_summary`
- [src/riskcopilot/console/static/js/disputes.js](../../src/riskcopilot/console/static/js/disputes.js): `findingsBlock`, `fraudSideMark`; [cases.js](../../src/riskcopilot/console/static/js/cases.js): `a2aBlock`
- [src/riskcopilot/db/migrations/0026_agent_to_agent.sql](../../src/riskcopilot/db/migrations/0026_agent_to_agent.sql), [0027_dispute_agent_assessment.sql](../../src/riskcopilot/db/migrations/0027_dispute_agent_assessment.sql)
- [tests/access/test_a2a.py](../../tests/access/test_a2a.py); [tests/api/test_api.py](../../tests/api/test_api.py): `test_open_disputes_with_a_finding_from_the_fraud_side_are_marked_and_can_be_listed_alone`
