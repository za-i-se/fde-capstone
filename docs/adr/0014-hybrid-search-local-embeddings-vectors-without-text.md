# ADR 0014: Hybrid search with a local embedding model; the vector database holds no text

- Status: Accepted (2026-12-13)
- Requirements: SRCH-01, LEAK-02, RES-04, RES-05, OVW-06, NFR-08, CICD-06, NEG-03, MB-03, MD-04

## Context

The copilot has to rest its answers on passages it can cite: the policy that sets a rule, the evidence of a dispute, complaints about a payment. That needs search over about 10,000 stored documents. The brief names three constraints for it: no clear sensitive value in embeddings or the vector store (one finding caps a rubric criterion), keyword search as the fallback when the vector database is unavailable, and a re-index on recovery. Restricted material must not come back through search results.

## Options considered

**How to search**

1. **Keyword search only** (PostgreSQL full-text). Exact on IDs and terms such as "CVV"; misses a question worded differently from the text.
2. **Vector search only.** Finds paraphrases; weak on IDs, tokens and rare terms, and there is nothing to fall back to.
3. **Both, merged.** Two rankings merged by position (reciprocal rank fusion), which needs no tuning of score scales.

**Where the vectors live**: pgvector inside the existing PostgreSQL (no new container, but the "vector database unavailable" failure cannot be rehearsed without stopping everything), or Qdrant as a container of its own.

**Where embeddings come from**: a provider's API (possibly better vectors; needs a key, costs money, sends every passage out of the machine, and CI would run against a stand-in), or a small open model on the machine.

**What the vector database stores**: the text of each chunk next to its vector (the usual set-up, one read per search), or the vector and IDs only.

## Decision

- **Chunks.** A policy is cut at its section headings, so that an answer can cite "POL-007, Card verification values". Its header (ID, version, owner) is not made into a chunk: it shares the title's words with every section and came back for any question about the policy without answering it. Complaints and evidence stay whole, or are cut at paragraph ends above 1,200 characters. A chunk has a citable ID (`policy:POL-007#2`) and lives in the `chunks` table with a full-text index (title weighted above section above text).
- **Hybrid search.** Every search asks PostgreSQL full-text and Qdrant for 30 candidates each and merges them by reciprocal rank fusion (k = 60). Each hit reports where each side ranked it.
- **Keyword ranking weighs rare words higher.** PostgreSQL's own ranking treats every word of a question alike. Each word is additionally weighted by its inverse document frequency (the idea of BM25), and a word in a title counts 2.5 times a word in the text, not PostgreSQL's default of 10 times.
- **An exact reference in the question is looked up, not guessed.** When the question holds a token or an ID (`EML_...`, `CB-77812`), chunks that literally hold it are ranked first by keyword search, and the keyword hits come before the vector hits. The embedding model never sees a token, so only keyword search can find one.
- **A local embedding model**: `BAAI/bge-small-en-v1.5` (384 dimensions, MIT licence, 66 MB) through fastembed and ONNX Runtime. No key, no cost, no passage leaves the machine, and CI runs the real model. Tokens in the text are replaced by the word for their kind ("[email]") before embedding: the model cannot read a token, and the vector then carries no trace of which value it was.
- **Qdrant holds vectors and IDs, no text.** A point's payload is the chunk ID, the filter fields (kind, audience, dispute, merchant), a fingerprint and the model name. The text is read from PostgreSQL by chunk ID. A full copy of the vector database therefore contains no sentence of any document. Point IDs and fingerprints are written so that they never contain a run of 13 or more digits, so a scan of the store for card numbers stays quiet.
- **A last check at the door of the index.** Before a chunk is stored, its text is checked once more for the shapes of sensitive data (card numbers, contact details, secrets), ignoring what protection itself leaves behind (tokens, removal markers, "XXXX"). A chunk that fails is not indexed and a `leakage_blocked` security event is written. The same check will stand in front of the language model.
- **Audience on every chunk and every search.** A chunk is marked `staff` (policies), `case_work` (complaints, evidence) or `restricted` (investigation notes, from step 7). A search states the audiences it may see and gets `staff` only if it states none. The filter is applied inside both searches, before the rankings are merged.
- **Degraded mode.** If the vector side fails for any reason (Qdrant stopped, the collection lost, the model missing), the search answers from keyword search alone within the 2-second timeout and marks the result as degraded, with a sentence that can be shown to the person asking.
- **Re-index = reconcile.** One command compares the chunks with what the vector database holds (by fingerprint and model name) and writes only what is missing or out of date, and removes what is left over. The first build, a repair after an outage and a routine update are the same command.
- The question a person types is never written to a log.
- **This replaces one point of [ADR 0005](0005-single-llm-gateway-module.md)**, which sent embedding calls through the LLM gateway. Embeddings are now computed on the machine and call no provider, so there is nothing for a gateway to guard; the check that the gateway would have made is the last check at the door of the index.

## Measured (full dataset: 28,554 chunks of 10,220 documents)

Share of questions whose right answer is among the first three hits (first hit in brackets). Report: [retrieval-quality.json](../evidence/retrieval-quality.json).

| Questions | Keyword only | Vector only | Hybrid |
|---|---|---|---|
| 41 policy questions, right policy, among the policies | 1.00 (0.88) | 0.98 (0.95) | 0.98 (0.95) |
| the same, right section of the policy | 0.90 (0.61) | 0.93 (0.78) | 0.88 (0.73) |
| 41 policy questions, right policy, among everything indexed | 0.80 (0.73) | 0.78 (0.73) | 0.85 (0.76) |
| the same, right section | 0.71 (0.56) | 0.73 (0.71) | 0.80 (0.63) |
| 90 evidence questions inside a dispute | 1.00 (1.00) | 1.00 (1.00) | 1.00 (1.00) |
| 100 questions that name a token | 1.00 (1.00) | 0.00 (0.00) | 1.00 (1.00) |

- The target, set before measuring, was the right policy in the first three hybrid hits for 90% of the policy questions: 0.98. The right section is among the first five hits for 0.93, by each of the three ways; the copilot hands the first five to the language model.
- Keyword search is what answers when the vector database is down: the right policy is then in the first three hits for all 41 questions.
- Vector search cannot find a token at all, by design; keyword search finds every one. This is why both are kept.
- Among the policies alone, vector search by itself is slightly ahead of the hybrid on the right section (0.93 against 0.88 in the first three). When complaints compete for the places, and for references, the hybrid is ahead.
- **How these numbers came about.** The first measurement used PostgreSQL's own ranking: keyword search then had the right policy in the first three hits for 0.83 of the questions and found a token in a phrased question for 0.20. Three changes followed, each for a cause seen in the results: inverse document frequency, the lower weight of title words, and leaving out the policy headers. The section labels and the token questions were added after the first measurement. The questions were not changed. Because the ranking was adjusted while looking at these questions, the numbers are a description of this corpus, not a forecast for another one.
- Leak check of both indexes: 410 planted values, card-number shapes and every other recognised shape searched for in 17 million characters of chunks, 16 million characters of embedding inputs and every point ID and payload: none found ([search-index-leak-check.json](../evidence/search-index-leak-check.json)).
- Outage drill with the real container: Qdrant stopped, the same search answered from keyword search and said "degraded mode"; started again, `status` reported the indexes in step and search was hybrid again.
- Building: 16 minutes for the first full build (28,574 chunks, laptop CPU); removing 20 chunks afterwards took seconds and embedded nothing.

## Trade-offs

- **Two stores to keep in step.** The reconcile command and `status` exist because of it; a chunk written to PostgreSQL is not searchable by meaning until the next index run.
- **One extra read per search**, from PostgreSQL by chunk ID, because the text is not in Qdrant. It is a primary-key lookup of at most 60 rows.
- **A small embedding model.** It reads English and at most 512 word pieces, and is weaker than large hosted models. The numbers below say what it achieves here.
- **The keyword ranking is our own SQL on top of PostgreSQL full-text**, not a tested BM25 implementation. It has no length saturation, and its two weights were chosen once and not searched.
- **Equal weights in the fusion** let a weaker ranking pull a right answer down a place or two, as the section numbers among the policies show.
- **The policies were written for this prototype** and do not contradict each other, and the test questions were written by the same person. Real internal documents are messier.
- **The first full build takes about 16 minutes** on a laptop CPU; a repair embeds only what is missing.
- **The application image does not yet carry the model file.** It is baked in when the API starts to search (step 8).

## Where in the code

- [src/riskcopilot/retrieval/chunking.py](../../src/riskcopilot/retrieval/chunking.py): `chunks_of`, `policy_sections`, `split_text`, `for_embedding`, the audiences
- [src/riskcopilot/retrieval/embedding.py](../../src/riskcopilot/retrieval/embedding.py): `FastEmbedder`: the local model; the only module that imports fastembed
- [src/riskcopilot/retrieval/vectors.py](../../src/riskcopilot/retrieval/vectors.py): `VectorIndex`: payload without text, mandatory audience filter; the only module that imports qdrant_client
- [src/riskcopilot/retrieval/indexer.py](../../src/riskcopilot/retrieval/indexer.py): `sync_chunks` (with the last check), `sync_vectors` (reconcile), `status`
- [src/riskcopilot/retrieval/search.py](../../src/riskcopilot/retrieval/search.py): `Retriever.search`, `fuse`, `keyword_search`, the degraded mode
- [src/riskcopilot/protection/text.py](../../src/riskcopilot/protection/text.py): `remaining_shapes`: the check used at the door
- [src/riskcopilot/db/migrations/0008_chunks.sql](../../src/riskcopilot/db/migrations/0008_chunks.sql): the `chunks` table, its full-text index and the audience constraint
- [compose.yaml](../../compose.yaml): the `qdrant` service
- [training/retrieval_quality.py](../../training/retrieval_quality.py) and [training/retrieval_questions.json](../../training/retrieval_questions.json): the evaluation and its questions
- [scripts/check_search_index_leaks.py](../../scripts/check_search_index_leaks.py): the leak check of both indexes on the full dataset
- [tests/retrieval/test_chunking.py](../../tests/retrieval/test_chunking.py): sections match the manuscripts of all 20 policies; cutting loses nothing
- [tests/retrieval/test_search.py](../../tests/retrieval/test_search.py): fusion, audiences, fallback, repair, the leak tests, and the same on a real Qdrant with the real model
