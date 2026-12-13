# ADR 0005: Every LLM and embedding call goes through one gateway module

- Status: Superseded (2026-12-13) by [ADR 0015](0015-llm-gateway-on-the-provider-sdk-claims-checked-by-code.md), which keeps the single gateway and replaces the LiteLLM SDK by the provider's SDK; embeddings are computed locally ([ADR 0014](0014-hybrid-search-local-embeddings-vectors-without-text.md)). Originally: accepted in principle (2026-12-12), the library to be confirmed at step 6.
- Requirements: LEAK-01, LEAK-02, RES-01, RES-02, OBS-01, OBS-02, OBS-04, TOK-01

## Context

Clear payment data in a prompt or an embedding caps the security score at 2. The copilot must report a degraded mode when the provider is down. Token usage and cost must be visible. CI must not spend money or produce different results on each run.

## Options considered

1. **Call the provider SDK wherever it is needed.** Least code, but every call site becomes a place to guard, trace and test.
2. **One thin in-house module, written from scratch.** Full control, but retries, timeouts, fallbacks and cost accounting must be written and tested by hand.
3. **One thin in-house module that uses the LiteLLM SDK (a Python library) inside.** LiteLLM provides one call shape across providers, timeouts, retries, model fallback, and token and cost accounting.
4. **LiteLLM Proxy or a managed AI gateway (a separate server).** Central keys, budgets and rate limits; the right shape for production, heavy for a one-person prototype.

## Decision

Option 3. No other module may import an LLM or embedding client. The in-house layer owns what must not be delegated: the last check for sensitive values before anything is sent (a hit blocks the call and raises a `leakage blocked` audit event), degraded-mode behaviour, tracing, and call and budget limits. Tests and CI use a deterministic fake behind the same interface. The fraud scoring path does not use this module at all (ADR 0002).

## Trade-offs

- A new dependency, which the dependency scan in CI must cover.
- The current LiteLLM feature set has not been verified yet. It is checked against the official documentation at step 6; this ADR is then updated to Accepted or superseded.
- Tests that pass with the fake say nothing about real model quality. Quality is measured separately on the golden set.
- Production replaces the in-process library with a proxy or a managed gateway. This difference is marked in the architecture document.

## Where in the code

See [ADR 0015](0015-llm-gateway-on-the-provider-sdk-claims-checked-by-code.md): the gateway is [src/riskcopilot/llm/gateway.py](../../src/riskcopilot/llm/gateway.py).
