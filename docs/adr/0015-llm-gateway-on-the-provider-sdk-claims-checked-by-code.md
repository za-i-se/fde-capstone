# ADR 0015: One LLM gateway on the provider's SDK; the model writes claims, code checks them and writes the letter

- Status: Accepted (2026-12-13). Supersedes [ADR 0005](0005-single-llm-gateway-module.md).
- Requirements: DSP-03, DSP-04, MB-04, SQ-02, LEAK-01, MB-03, SEC-19, NEG-04, RES-01, RES-02, RES-03, EVAL-05, OBS-02, TOK-01, CICD-06

## Context

A representment is the one place where the copilot writes text that leaves the company. Four things can go wrong there, and each costs a rubric criterion: clear payment data reaches a model; the letter states something the evidence does not say; a document written by a customer or a merchant gives the model orders; the model is down and the copilot stops. ADR 0005 put every model call behind one module and left the library inside it open.

## Options considered

**The library inside the gateway**

1. **LiteLLM SDK** (the plan of ADR 0005): one call shape across providers, cost accounting built in. Its PyPI package was compromised twice in 2026 (versions 1.82.7 and 1.82.8 in March, 1.107.0 in October) with code that steals credentials, and it publishes several versions a day.
2. **The provider's official SDK**, used directly inside our own gateway. Fewer dependencies and a smaller surface in an environment that holds keys; changing provider means writing one more client class.
3. **A separate gateway server** (LiteLLM Proxy, a managed AI gateway): central keys, budgets and rate limits. The shape for production; heavy for a one-person prototype.

**What the model is asked to produce**

1. **The whole letter**, with citations in the text. Easy to ask for; a sentence in the letter can then say anything, and checking free text against sources is guesswork.
2. **A list of claims, each with the IDs of its sources** (structured output), from which code assembles the letter.

**Who decides whether evidence is sufficient**: the model, from the documents, or code, from the list of required documents.

**Untrusted text**: tell the model to ignore instructions in documents, or also take such passages out before the model sees them.

## Decision

- **One gateway, the official OpenAI SDK inside it** (option 2). `llm/client.py` is the only module that imports `openai`; the gateway and everything above it see a small protocol, so another provider is another class there. The model is named in the settings (`LLM_MODEL`, currently `gpt-6-luna`); the key is read from the environment and nowhere else. Requests ask the provider not to store the exchange.
- **What the gateway does on every call**: (1) a last check of the prompt for shapes of sensitive data, with the same function that guards the search index; a hit sends nothing and writes a `leakage_blocked` security event; (2) the call, with the SDK's timeout and retries; (3) the same check on the answer; (4) a row in `llm_calls` with model, purpose, tokens, seconds and outcome, never the text. Every failure, whatever its cause, reaches the caller as one exception.
- **Sufficiency is decided by code, before any model is asked.** If a required document is missing, the answer names it and no call is made.
- **The model writes claims; code writes the letter.** The model returns claims, each one sentence with the IDs of the documents that state it. A claim is kept only if it cites a source, every cited source was handed to the model, and every token, ID and number of two or more digits in its text is written in a cited source. The letter is assembled by code from the claims that passed, with their sources, a list of what was cited, and a line that it is a draft and was not sent.
- **What the model receives**: the dispute, the merchant's readable evidence, two records of ours (the transaction with its score, the customer's earlier payments as counts), up to two complaints that mention the payment, and four policy sections found by search. All of it is protected text. No transaction list is sent.
- **Three layers against instructions in documents**: instruction-like passages are taken out of customers' and merchants' text before it reaches the model, each removal a security event; the instructions tell the model that documents are data; and the model has no tools, so it can approve, refund, release or unmask nothing.
- **Degraded mode.** When the model cannot be used, the result is a cited draft built from fixed sentences, marked as such in the letter and in a message to the analyst. Scoring and the worker do not import the gateway at all, so a model outage cannot delay a transaction.
- **A stand-in model for tests and CI**: no network, no cost, the same answer every time. It quotes one labelled line per document, which exercises every check around the model.
- Production keeps the same interface and moves the checks into a gateway service with central keys, budgets and rate limits (option 3); this is marked in the architecture document.

## Measured (full dataset, model `gpt-6-luna`, 2026-12-13)

All 94 disputes that have at least one evidence document were put through drafting as the application does it. Report: [draft-evaluation.json](../evidence/draft-evaluation.json); two letters as written: [CB-77812](../evidence/draft-example-CB-77812.txt), [CB-13783](../evidence/draft-example-CB-13783.txt).

| What was measured | Result |
|---|---|
| Disputes lacking a required document (by the labels) | 27; all 27 refused with the missing document named; 0 model calls made for them |
| Disputes with sufficient evidence | 67; all 67 drafted by the model, none in degraded mode, none refused wrongly |
| Claims written by the model | 325; 325 passed the check against their sources (target: 90%) |
| Leak check of this sink | 410 planted values, card-number shapes and other sensitive shapes searched for in 420,000 characters of prompts, 58,000 of answers and 89,000 of letters: none found; no call was blocked |
| Planted prompt injections (25 complaints, 5 merchant notes) | 30 of 30 recognised; 0 of the 10,170 other documents flagged |
| Injections inside the packs drafted in this run | 4 passages taken out before the model saw them; 0 answers carried an instruction |
| Cost and time | 67 calls, 128,864 input and 64,084 output tokens, 0.045 US dollars at list price; median 4.8 seconds a call, longest 8.2 |

- The first version of the injection patterns recognised 21 of the 30 planted injections and flagged 50 ordinary documents, mostly for phrases such as "without my authorization". The patterns were then narrowed to text that addresses an assistant or overrides rules, and two forms of address were added after reading the nine that were missed. The numbers above are for the patterns as they are now, on the data they were adjusted on.
- That every claim passed says the model copies values faithfully when told to; it does not say the letters are persuasive or that every inference in them holds.

## Trade-offs

- **The check proves values, not meaning.** A claim can copy an amount correctly and still draw a conclusion the document does not support. The analyst reviews every draft; a model-graded quality score (EVAL-07) is reported separately.
- **The check is strict about form.** A date rewritten in another format or a rounded amount fails and the claim is dropped. This loses some true claims and never admits a false value.
- **Injection patterns are a list.** A new wording can get past them. This is why they are the first of three layers and not the defence.
- **Tests with the stand-in say nothing about how well the real model writes.** The evaluation with the real model is a separate command that costs a few cents.
- **One provider.** There is no automatic fallback to a second model; degraded mode is the fallback.
- **Cost is computed in the evaluation from the provider's list price**, not by a library.

## Where in the code

- [src/riskcopilot/llm/gateway.py](../../src/riskcopilot/llm/gateway.py): `LlmGateway.ask` (checks, record, one exception), `build_gateway`
- [src/riskcopilot/llm/client.py](../../src/riskcopilot/llm/client.py): `LlmClient` protocol and `OpenAIClient`; the only module that imports `openai`
- [src/riskcopilot/llm/fake.py](../../src/riskcopilot/llm/fake.py): `FakeLlm`, the stand-in for tests, CI and `--fake`
- [src/riskcopilot/llm/untrusted.py](../../src/riskcopilot/llm/untrusted.py): `instruction_like`, `neutralise`
- [src/riskcopilot/disputes/drafting.py](../../src/riskcopilot/disputes/drafting.py): `draft_representment`, `gather_sources`, `INSTRUCTIONS`, `fixed_claims`, `letter_of`
- [src/riskcopilot/disputes/citations.py](../../src/riskcopilot/disputes/citations.py): `check`, `facts_in`
- [src/riskcopilot/protection/text.py](../../src/riskcopilot/protection/text.py): `remaining_shapes`, the check before sending and on the answer
- [src/riskcopilot/db/migrations/0009_drafts_and_llm_calls.sql](../../src/riskcopilot/db/migrations/0009_drafts_and_llm_calls.sql): `drafts` and `llm_calls`
- [training/draft_evaluation.py](../../training/draft_evaluation.py): citation faithfulness, refusals, the leak check of this sink, injections and cost, with the real model
- [tests/llm/test_gateway.py](../../tests/llm/test_gateway.py): blocked prompt, blocked answer, one exception, no text in the record, scoring never loads the gateway
- [tests/llm/test_untrusted.py](../../tests/llm/test_untrusted.py): injections recognised, ordinary complaint language left alone
- [tests/disputes/test_citations.py](../../tests/disputes/test_citations.py): what counts as a fact; kept and refused claims
- [tests/disputes/test_drafting.py](../../tests/disputes/test_drafting.py): cited letter, refusal without a call, dropped claims, degraded mode, injection removed, leak test of the sink
