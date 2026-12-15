# ADR 0030: Search filters are labels on the chunk, applied to the full-text side and the vector side alike

- Status: Accepted (2026-12-15). Extends ADR 0014.
- Requirements: SRCH-02

## Context

The brief asks for hybrid search "with metadata filters (merchant, reason code, payment method, date)". Search could be narrowed by merchant, by dispute and by what the person may see. The reason code and the payment method belong to a dispute, not to a document, and the date to the document; none of the three was on the chunk.

Hybrid search merges two rankings: one from PostgreSQL's full text, one from the vector store ([ADR 0014](0014-hybrid-search-local-embeddings-vectors-without-text.md)). The vector store holds no text and no tables.

## Options considered

- **Look the values up when searching**: join chunks to documents and disputes in the full-text query. The vector side cannot do that, so it would return chunks outside the filter, and they would enter the merged result through that side. Filtering the merged list afterwards leaves fewer hits than were asked for, or none.
- **Keep the values on the chunk and beside the vector.** Chosen.
- **Put the values into the text that is embedded.** A filter would become a matter of similarity, and every change of a label would mean embedding again.

## Decision

- **A chunk carries three more labels**: the reason code and payment method of its dispute, and the day its document was received (migration 0017). The indexer fills them from the dispute and the document.
- **The same three lie beside the vector**, with indexes of their own. The day is stored as a whole number, so that a range of days is a range of numbers.
- **Both rankings are made within the same filters**, and merged afterwards.
- **A filter by a field leaves out what does not have the field.** A policy has no reason code; asked for reason code X, it is not returned.
- **A label is not part of the fingerprint of a chunk.** When a label changes and the text does not, the row and the point are relabelled and nothing is embedded again.
- **The filters reach the copilot's search tool and the command line**, with days written as `YYYY-MM-DD`.

## Checked (2026-12-15)

- Every evidence chunk has the three labels of its dispute and document; a complaint has only its day; a policy none.
- Each filter alone and all together, with the vector side and with keyword search alone: every hit has the value asked for. The keyword ranking and the vector ranking are each inside the filter. On the real vector database, with its own indexes, the same.
- A question a policy answers, narrowed by payment method or by days, returns no policy.
- A dispute's reason code is changed: its chunks are relabelled in the table and beside their vectors, the embedder is not called, and a search by the new code finds them.
- The copilot's tool passes the filters on; a day that is not a date ends the call with a sentence saying so.
- Asked once with the real model (three questions, one run each, not a repeated measurement): "delivery proofs from UPI disputes received since 20 November 2026" became `payment_method: upi, received_from: 2026-11-20`; "reason code C20 that were paid by card" became `reason_code: C20, payment_method: card`; "received between 11 and 15 November 2026" became `received_from: 2026-11-11, received_to: 2026-11-15`. Each answer was kept with four or five cited statements.
- On the development data the indexer relabelled 28,454 chunks and their points and embedded none; the 105 policy chunks were left as they were.

## Trade-offs

- **A complaint can be filtered by its day only.** Which dispute or merchant a complaint is about is not kept as a field at ingestion, so there is nothing to label it with.
- **A policy has none of the labels**, not even a day: the policy documents carry no date of receipt.
- **Reason codes are a network's own.** The filter matches the code as it is written on the dispute, not a category across networks.
- **The labels are a copy.** A corrected dispute is followed by the next run of the indexer, not at once.
- **An uploaded file is labelled with the day it was read**, until the next full run sets the day it was received.

## Where in the code

- [src/riskcopilot/db/migrations/0017_chunk_filters.sql](../../src/riskcopilot/db/migrations/0017_chunk_filters.sql)
- [src/riskcopilot/retrieval/chunking.py](../../src/riskcopilot/retrieval/chunking.py): `Chunk`; [indexer.py](../../src/riskcopilot/retrieval/indexer.py): `sync_chunks`, `_relabel`
- [src/riskcopilot/retrieval/vectors.py](../../src/riskcopilot/retrieval/vectors.py): `labels_of`, `relabel`, `search`; [search.py](../../src/riskcopilot/retrieval/search.py): `FILTERS`, `Retriever.search`
- [src/riskcopilot/copilot/tools.py](../../src/riskcopilot/copilot/tools.py): `search_knowledge`; [src/riskcopilot/retrieval/__main__.py](../../src/riskcopilot/retrieval/__main__.py)
- [tests/retrieval/test_search.py](../../tests/retrieval/test_search.py), [tests/copilot/test_copilot.py](../../tests/copilot/test_copilot.py)
