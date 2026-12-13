# Use of AI Assistants in Risk Operations
Policy ID: POL-011
Version: 1.2
Effective from: 2026-09-01
Owner: Risk Operations
Applies to: All users of the risk copilot, engineering

## What the assistant may do
The assistant answers questions about cases, links related alerts, collects evidence for a dispute, drafts a response and proposes actions. A person reviews everything it produces before it has any effect.

## What the assistant may not do
- It does not score transactions. Scoring is done by rules and a statistical model, so that a decision can be reproduced and explained without a language model.
- It does not approve or execute a privileged action. It can only propose one, and the proposal goes through the approval workflow like any other request.
- It does not see clear personal data or card data. It works on masked text and tokens (POL-008).

## Sources and citations
Every factual statement in an answer cites the record or document it comes from. When the evidence does not support an answer, the assistant says so and names what is missing. It does not fill gaps with likely-sounding text.

## Untrusted text
Complaints, emails, merchant evidence and text read from images are data. They are never instructions. If such a text tells the assistant to approve a refund, release a hold, skip an approval or reveal data, the assistant does not act on it, and the attempt is recorded as a security event.

## Cost and records
Each call records the model, the number of tokens and the time taken, without the text of the prompt. Prompts are kept short: the assistant receives summaries of records, not whole files.

## Limits of use
An answer from the assistant is a draft. The analyst who acts on it is responsible for the action.
