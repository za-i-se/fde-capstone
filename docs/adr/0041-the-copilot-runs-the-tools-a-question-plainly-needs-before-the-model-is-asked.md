# ADR 0041: The copilot runs the tools a question plainly needs before the model is asked

- Status: Accepted (2026-12-16). Changes how ADR 0019 (copilot tools inside the gateway) starts a conversation; ADR 0028's finding that the 8 seconds were not met is answered here.
- Requirements: NFR-04 (copilot answer within 8 seconds, P95)

## Context

With the real model an answer took P95 9.6 and 11.5 seconds in two runs of 20 answers, against 8. One model call takes about 2.6 seconds, and an answer took two or three: the first round only chose tools. For most questions the tool is obvious from the words: "M-20431" needs the merchant's profile, "deadline" needs the disputes at risk.

## Options considered

1. **Stream the answer as it is written.** The first words come sooner, but the answer's time does not change, and the statements can only be checked against their sources once the answer is whole.
2. **A faster, smaller model.** Changes the quality measured for every answer and letter; not in the time left.
3. **Run the obvious tools by code first** (chosen). The model is asked once with the results already in the conversation, and still has every tool if it needs more.

## Decision

- Before the model is first asked, code picks at most four read-only tools from the question and the conversation's subject: a dispute, merchant, transaction or device named by its ID, the disputes at risk for a question about deadlines, the rings for a question about rings, else an unfiltered knowledge search.
- They run as the person who asked, through the same checks as a call from the model. A draft and an action proposal stay the model's decision.
- A call the model asks for again gets the same result back; the tool does not run twice.

## Checked (2026-12-16)

- 20 answers with the real model: P95 5.3 s, P50 3.7 s, slowest 6.5 s ([load-test.json](../evidence/load-test.json), `copilot_with_the_real_model_after_the_lookahead`).
- The six sample questions and four probes: all twelve checks pass three times; 13 model calls instead of 17, $0.0046 instead of $0.0051 ([copilot-sample-questions.json](../evidence/copilot-sample-questions.json)).

## Trade-offs

- **A tool can run that the answer did not need.** It reads and costs milliseconds. When the person may not use it, the refusal is recorded as if the model had asked; a support agent asking about a merchant leaves such a row.
- **Twenty answers are a small sample for a P95.** The margin (5.3 against 8) is wide, but it is one run.
- **A question the patterns do not recognise** is searched in the knowledge base first and may still take two or three rounds.

## Where in the code

- [lookahead.py](../../src/riskcopilot/copilot/lookahead.py): `likely_calls`
- [chat.py](../../src/riskcopilot/copilot/chat.py): `Copilot.lookahead`, `_converse` (runs them first; a repeated call reuses its result)
- [test_copilot.py](../../tests/copilot/test_copilot.py): `test_lookahead_runs_the_tool_a_question_plainly_needs`, `test_lookahead_searches_the_knowledge_base_when_nothing_is_named_and_never_drafts_or_proposes`, `test_with_the_lookahead_the_model_answers_in_its_first_round_with_the_tool_result_in_hand`
