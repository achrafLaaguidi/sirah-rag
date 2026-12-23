# Retrieval and evaluation

## Retrieval flow

`RetrievalService` is independent of answer generation. It validates and
conservatively normalizes the query (Unicode NFC and whitespace only), embeds
one or more Arabic, French, or mixed-language queries through the existing
`EmbeddingService` interface, initializes the configured Qdrant collection,
and requests a bounded candidate set. Historical source text is not rewritten.
The BGE-M3 adapter remains lazy; ordinary tests and the synthetic smoke mode do
not download model weights.

The Qdrant collection enforces one vector dimension. New points record the
embedding model and dimension in their payload. Retrieval rejects an explicit
query/index model mismatch and warns if older points lack a model marker, since
compatibility cannot then be verified.

## Filters, ranking, and evidence

`retrieve(query, top_k=5, filters=None, score_threshold=None)` returns the
original and normalized query, effective configuration, ranked evidence,
diagnostics, and warnings. `retrieve_many` embeds a batch together and returns
one independent response per query.

Supported filters include source IDs, document IDs, source type, chapter or
section, volume, language, reliability status, and a restricted set of exact
metadata fields. Filter names and values are validated before the Qdrant
request. `top_k` and candidate count are bounded; score thresholds are cosine
similarity values from -1 through 1.

Ranking is deliberately simple and inspectable: preserve the original Qdrant
score, order ties deterministically by chunk ID, keep the best result per chunk
ID, suppress highly overlapping passages, and prefer another source when a
candidate is within the configured score tolerance. These heuristics do not
assess historical reliability or narration authenticity.

Evidence preserves chunk, source and document IDs; title, author, chapter,
volume, page range, text, score, reliability status, and source type. Source
catalog metadata is attached when available. Missing or unknown fields are
retained as unknown and listed in `missing_provenance`; incomplete citations
produce explicit warnings. Page values are not inferred.

## Evaluation data and metrics

`data/evaluation/retrieval-evaluation.schema.json` defines evaluation datasets.
Each case has a query, language, relevance status, optional relevant chunk or
source IDs, optional expected references, and notes. Synthetic fixtures are
clearly labeled and are not Seerah ground truth. Human-verified labels must
only be used after their relevance judgments and references have been
independently checked; unverified cases are excluded from metric calculations.

The evaluator reports per-query and macro-averaged:

- **Recall@K** — relevant IDs retrieved in the first K, divided by all known
  relevant IDs; zero when no relevant IDs are supplied.
- **Precision@K** — relevant IDs in the first K divided by K.
- **MRR@K** — reciprocal rank of the first relevant result within K, or zero
  if there is no hit within K.
- **Hit Rate@K** — one when at least one relevant ID appears in the first K,
  otherwise zero.

Duplicate retrieved IDs count once. Unverified cases are listed in the report
but excluded from averages. When a case has only relevant source IDs, source
IDs are used as its relevance unit; otherwise chunk IDs are used. An empty
retrieved list or a case with no relevant IDs yields zero metric values.

Run the smoke evaluation without downloading model weights or contacting a
remote Qdrant instance:

```sh
python scripts/evaluate_retrieval.py \
  --dataset data/evaluation/synthetic_retrieval.json \
  --synthetic-smoke \
  --k 1 3 5 \
  --output /tmp/seerah-rag-retrieval-report.json
```

For actual evaluation, omit `--synthetic-smoke`; configure the existing BGE-M3
and Qdrant settings, and provide an appropriately labeled dataset. The report
contains the dataset type, execution mode, filters, timestamp, per-query
diagnostics, and metrics. It is not a historical accuracy claim.

## Limitations

- Synthetic results test wiring, not historical retrieval quality.
- Human-verified Seerah retrieval labels are not included yet.
- Similarity is not proof that a passage is authentic, accurate, or
  contextually sufficient.
- Retrieval does not generate an answer or independently grade a narration.
- Existing index points without model metadata cannot be fully checked for
  embedding compatibility.
- Heuristic overlap suppression and source diversity can change ordering;
  configuration and original scores are included for review.


## Remote Shamela MCP provider (Phase 6)

Remote Shamela MCP is the default retrieval provider. Set `RETRIEVAL_PROVIDER=qdrant` to opt into local/remote Qdrant retrieval. The provider connects to `SHAMELA_MCP_URL` (default `https://mcp.shamela.ws`), performs MCP initialization and runtime tool discovery, and uses `shamela_find` for the initial search when advertised. `shamela_find_scoped` is not used as an initial-search fallback; it is reserved for a later constrained follow-up workflow. Search arguments are derived from the selected tool's advertised schema, and unsupported required parameters fail closed rather than being guessed. It sends only the user's bounded query and requested result limit; it does not download books, enumerate complete works, mirror the corpus, or persist retrieved passages.

The adapter maps returned passage text and available book/author/edition/volume/printed-page/source URL metadata into the existing `Evidence` contract. Missing metadata remains `unknown` and is listed in `missing_provenance`. If the server supplies no numeric relevance score, the adapter uses a neutral placeholder and emits a warning; this value is not a semantic confidence score. Shamela results are remote lexical evidence and do not establish narration authenticity. The existing answer-generation and citation validation layers remain unchanged.

Shamela does not support the local Qdrant metadata-filter contract; non-empty filters are rejected rather than silently ignored. Qdrant is an explicit opt-in and is selected with `RETRIEVAL_PROVIDER=qdrant`; BGE-M3 embeddings are used only in that mode. The provider uses the existing `httpx` dependency and closes its HTTP client on application shutdown. Unit tests mock MCP responses; a live server handshake and actual tool-schema compatibility still require a separately executed integration test.


### Live connectivity check

After configuring the endpoint, run a small read-only live check from a machine with outbound HTTPS access:

```sh
python scripts/check_shamela_mcp.py
python scripts/check_shamela_mcp.py "الهجرة النبوية"
```

The command prints the discovered tool names and a bounded evidence preview. It does not download books or persist returned passages. A successful mocked unit test does not prove live connectivity; record the live check output separately. The endpoint is documented by Shamela as a free, read-only MCP connection without an API key: [Shamela MCP guide](https://shamela.ws/mcp-guide/).
