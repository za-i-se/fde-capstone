# ADR 0022: Traces are made in one module that lets only listed attributes out; the viewer was chosen by running two candidates on the same spans

- Status: Accepted (2026-12-14)
- Requirements: OBS-01, MD-07, LEAK-03, NFR-22

## Context

The brief asks for "end-to-end tracing from transaction ingestion through scoring, case creation, LLM call, approval and action", and asks to show it ("visible in a dashboard or log view").

It also names traces as one of the exits that must not leak ("logs, traces and error messages"). A trace is built to carry details: the usual tooling for language models records the whole prompt and the whole answer on the span, and the usual tooling for web frameworks records addresses and headers. In this system the prompt holds case notes and transaction details, and an address can hold an ID typed by a person.

The work is not one piece. A transaction is scored within milliseconds by a process that loads no language-model code; a person looks at the case hours later, asks the copilot, proposes an action; a second person approves it. The transaction and the worker are separated by the event stream.

## Options considered

**Where spans are made**: automatic instrumentation (FastAPI, psycopg, the OpenAI SDK) plus a filter that removes what must not leave; or one module of our own that is the only place a span can be made, with a list of the attribute names that exist.

**How a trace crosses the event stream**: not at all (two traces, joined by the transaction's ID); or the trace context in the headers of the message.

**Which transactions are traced**: all; a random share; or a share picked by the transaction's ID at ingestion plus every transaction that raises an alert.

**Where the traces are stored and looked at**: Arize Phoenix; Jaeger; or a table in our own PostgreSQL with a screen in the console.

## Decision

- **OpenTelemetry for making and sending spans** (the SDK and the OTLP/HTTP exporter; three packages). The viewer is then a matter of one address.
- **One module makes every span** ([tracing.py](../../src/riskcopilot/tracing.py)). Only the attribute names in `ALLOWED` exist: IDs, counts, versions, outcomes, durations. A text passes the same net as a log line and is cut to 200 characters. A failed span records the kind of the error, never its message. `SafeExporter` applies the same rules again at the exit, so a span made past the module is filtered too. A test fails when any other file of the application uses the OpenTelemetry API.
- **No automatic instrumentation.** The model call is one span made by the gateway, with the purpose, the model, the outcome, the token counts and the seconds. The prompt and the answer have no attribute name, so they cannot be recorded by a setting that was forgotten. A request is named by its route pattern (`POST /api/actions/{action_id}/approve`), so an ID is an attribute and never part of a name.
- **The trace context travels in the headers of the message** (`traceparent`), so ingestion and the worker are one trace.
- **Traced: a share of the transactions picked by their ID at ingestion (5% by default), and every transaction that raises an alert** whether or not it was picked. The worker makes its spans after the work, from times it measured, so a transaction that is not traced costs two readings of the clock.
- **The pieces of work that people do later are traces of their own, joined by IDs.** The worker's spans name the case the alert went into; the proposal of an action names its case; every step of an action names the action. Every answer of the API carries the ID of its trace (`X-Trace-Id`).
- **Tracing never stops the work.** Spans are sent in the background; when the viewer does not answer, or the queue is full, they are dropped. Without a configured address nothing is made.
- **Viewer: Arize Phoenix**, pinned to one version, started only on request (`make traces`), with everything it does besides receiving and showing traces switched off (below).

## Measured (2026-12-14)

All numbers are from [tracing_evidence.py](../../scripts/tracing_evidence.py), written to [tracing.json](../evidence/tracing.json). The small dataset (6,000 transactions) went through ingestion, the real event stream and the worker; a demo user asked the copilot one question with the configured model, and a payout hold was proposed, approved, executed and released again.

**What reached the viewer and was read back from its API**

| Check | Result |
|---|---|
| Spans in the viewer | 4,307 |
| A transaction picked at ingestion | one trace: `ingest.publish`, `worker.transaction`, `worker.score`, `worker.store` |
| Transactions traced from ingestion on | 298 of 6,000 (setting: 5%) |
| Alerts with a trace, and naming their case | 1,086 of 1,086 |
| The question to the copilot | one trace: the request, `copilot.answer`, two `llm.call`, one `copilot.tool` (`merchant_profile`); 3,153 tokens in, 268 out |
| The action | three requests of two people, found together by `action.id`: proposed, approved, verified; the proposal names its case |
| Planted values (of the dataset's canaries) in any span | 0 |
| Shapes of card numbers, or of other sensitive data, in any span | 0 |
| Attribute names outside the list | 0 |
| The text of the question in any span | not found |

**The two viewers** received the same spans from the same code; only the address was changed.

| | Arize Phoenix 23.0.0 | Jaeger 2.23.0 |
|---|---|---|
| Received | 4,288 pipeline spans in 1,330 traces | 4,288 pipeline spans in 1,330 traces |
| Memory of the container | 513 MiB idle, 525 MiB after the spans | 31 MiB after the spans, 65 MiB after they were read back |
| Image on disk | 1.45 GB | 169 MB |
| Licence | Elastic License 2.0 | Apache 2.0 |
| Keeps traces over a restart, as started here | yes (a file in a volume) | no (memory) |
| Shows a model call as a model call (model, tokens, cost per trace) | yes | no (attributes of an ordinary span) |
| What it does besides tracing, as shipped | sends usage analytics, fetches fonts and model prices, an assistant with web access and a shell, a model playground, code sandboxes, an MCP server | nothing |

The third option, a table of our own, was not built. It needs no new service, but a writer, a retention rule and a screen that draws a trace as bars over time would have to be written and tested, and a viewer does that part well. It stays the fallback: `SafeExporter` wraps any exporter, so writing to PostgreSQL is one more exporter behind it.

**What decided it: Phoenix.** Both show the trace of a transaction equally well. The traces a person opens in this system are mostly those of the copilot, and there Phoenix shows what was asked of the model in the terms that matter (which model, how many tokens, how long, at what cost) without our code naming attributes for one viewer only. Its price is the size, the licence, and what it does by default.

**What had to be switched off.** As started first, the viewer refused every span (its image turns authentication on when it listens on more than the local machine), and its start-up report listed usage analytics, an assistant with web access, a shell on the server and GitHub tools as enabled. Twelve settings in [compose.yaml](../../compose.yaml) switch these off; the start-up report then lists each of them as disabled. While the viewer refused the spans, the run went on through ingestion, the worker and the API without an error and lost only the spans, which is the behaviour that was wanted.

**What tracing costs the worker** (reading, scoring and the tracing of one transaction; storing is the same in all three and is left out; 6,000 transactions, the middle of three runs):

| | Transactions traced | Mean per transaction | Median | 99th percentile |
|---|---|---|---|---|
| Tracing off | 0 | 15.5 µs | 15.3 µs | 19.8 µs |
| The default (5% and every alert) | 1,556 | 78.1 µs | 22.0 µs | 206.1 µs |
| Every transaction | 6,000 | 209.8 µs | 198.9 µs | 245.3 µs |

A traced transaction costs about 0.19 ms (three spans); one that is not traced costs nothing that can be measured. With every transaction traced in this loop (about 5,000 a second) the queue to the viewer filled and spans were dropped; the worker was not slowed. In the pipeline run at the default share nothing was dropped.

## Trade-offs

- **"End to end" is several traces joined by IDs, not one.** From ingestion to the stored alert is one trace. What people do about the case later (a question, a proposal, an approval) are traces of their own; they are found from the transaction's trace by the case's ID and from each other by the action's ID. One trace over hours and several people would need a trace context stored with the case, and was not built.
- **A question to the copilot does not name a case on its span.** The subject of a conversation is free text. The tool calls of the answer are in the trace; which case they were about is in the conversation's record, not in the span.
- **Every new attribute needs a line in the list.** That is the point, and it is also friction: something useful that nobody listed is not recorded.
- **Less detail than automatic instrumentation.** There is no span per database query. A slow request shows which step was slow, not which query.
- **Phoenix's licence is the Elastic License 2.0**, not an open-source licence: it may be used and changed, but not offered to others as a hosted service. That fits a team's own tool.
- **Phoenix is large** (1.45 GB on disk, half a gigabyte of memory) for a tool that is started on request.
- **The twelve settings fit this version.** A later version may add something that is on by default. The version is pinned, and an update means reading its start-up report again.
- **The viewer's menu still shows its playground and chat entries.** With no model provider allowed and no key they have nothing to call; what they do in that state was not tried.
- **No authentication on the viewer**, like the other local services; the port is bound to the local machine. A shared deployment must switch it on and give the processes a key; sending that key was not built or tried.
- **The spans hold staff IDs and the IDs of transactions, merchants, cases and actions.** They are identifiers, not clear values, and the viewer should still be treated as an internal system.
- **The viewer is not part of CI.** The tests check the spans in memory (what is in them, what joins them, that a dead collector stops nothing). That the spans arrive in a real viewer is checked by the evidence script, by hand.
- **The worker's cost was measured without the database.** What tracing costs against the whole path of a transaction belongs to the load test (P1d).
- **Retention is not set.** The viewer keeps what it receives until its volume is removed.

## Where in the code

- [src/riskcopilot/tracing.py](../../src/riskcopilot/tracing.py): `ALLOWED`, `safe_attributes`, `SafeExporter`, `configure`, `sampled`, `span`, `record`, `headers`, `trace_id`
- [src/riskcopilot/ingestion/runner.py](../../src/riskcopilot/ingestion/runner.py): the span `ingest.publish` and the headers of the message
- [src/riskcopilot/stream/bus.py](../../src/riskcopilot/stream/bus.py), [kafka.py](../../src/riskcopilot/stream/kafka.py), [memory.py](../../src/riskcopilot/stream/memory.py): headers on a message
- [src/riskcopilot/worker.py](../../src/riskcopilot/worker.py): `_trace` (`worker.transaction`, `worker.score`, `worker.store`), `worker.correlate`
- [src/riskcopilot/llm/gateway.py](../../src/riskcopilot/llm/gateway.py): `llm.call`; [src/riskcopilot/copilot/tools.py](../../src/riskcopilot/copilot/tools.py): `copilot.tool`
- [src/riskcopilot/api/main.py](../../src/riskcopilot/api/main.py): the span of a request and `X-Trace-Id`; [src/riskcopilot/api/routes.py](../../src/riskcopilot/api/routes.py): `copilot.answer`, `action.propose`, `action.step`; [src/riskcopilot/access/views.py](../../src/riskcopilot/access/views.py): `dispute.draft`
- [src/riskcopilot/config.py](../../src/riskcopilot/config.py): `trace_endpoint`, `trace_sample_ratio`, `trace_project`
- [compose.yaml](../../compose.yaml): the service `phoenix` and its settings; [Makefile](../../Makefile): `traces`
- [tests/test_tracing.py](../../tests/test_tracing.py), [tests/api/test_tracing_api.py](../../tests/api/test_tracing_api.py), [tests/stream/test_stream.py](../../tests/stream/test_stream.py) (headers on the real broker)
- [scripts/tracing_evidence.py](../../scripts/tracing_evidence.py), [docs/evidence/tracing.json](../evidence/tracing.json)
