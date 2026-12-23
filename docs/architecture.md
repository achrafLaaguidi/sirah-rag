# Architecture

## Status

Phase 2 implements a local, restartable document-to-vector pipeline, Phase 3
adds retrieval and synthetic evaluation, Phase 4 adds grounded answer
generation through a remote OpenAI-compatible endpoint, and Phase 5 exposes
these services through a FastAPI backend. A lightweight browser frontend is implemented in Phase 7.
The source catalog remains a research index: only inputs with explicitly
verified usage rights may be ingested.

## Logical components

1. **Source catalog and rights review** — register candidates using
   `data/schemas/source.schema.json`; verify exact editions and rights before
   acquisition.
2. **Extraction and provenance** — extract selectable text from UTF-8 TXT and
   PDF while retaining page locations and a raw extraction record.
3. **Cleaning and chunking** — normalize Unicode and whitespace conservatively,
   keep punctuation and diacritics, and produce deterministic, bounded chunks.
4. **Embeddings and indexing** — generate BGE-M3 dense vectors on demand and
   store traceable payloads in local or remote Qdrant.
5. **Retrieval and evaluation** — reuse the BGE-M3 embedding interface, search
   Qdrant with validated metadata filters, rank and deduplicate traceable
   evidence, and compute retrieval metrics on explicitly labeled datasets.
6. **Grounded answer generation** — provide retrieved passages to a configured
   remote model, validate structured evidence IDs, and surface uncertainty
   instead of inventing facts.
7. **Remote Shamela MCP retrieval (optional)** — query the read-only remote Shamela MCP endpoint at request time, discover the tools and schemas it actually advertises, and map bounded returned passages into the shared evidence contract without mirroring complete books.
8. **Backend API** — expose validated retrieval and generation workflows for
   Arabic, Darija, French, and English with in-memory conversation history.
9. **Web interface** — the static browser client consumes the REST API without changing retrieval or generation services.

## Data flow

Permitted source with verified rights -> catalog -> raw extraction by page ->
conservative cleaning -> chunks with stable source references -> embeddings
and Qdrant index -> retrieved evidence -> generated response with citations ->
evaluation and user review.

Every transformation should preserve a link back to its original source and
location. Disputed or uncertain narrations must not be silently presented as
unqualified fact.

The source catalog contains eight candidate classical works. Its unknown and
unverified fields are deliberate; a catalog record is not a rights decision,
acquisition record, or authenticity judgment. See `docs/source-acquisition.md`
before acquiring any source.

## Deployment and compute boundaries

- Keep application code, configuration, and small synthetic tests in Git.
- Keep source documents, derived corpora, embeddings, vector indexes, and model
  artifacts out of Git unless a later, explicit policy permits a small fixture.
- Use Colab for heavy embedding, model, and large-corpus workloads; use Drive
  for durable storage of documents and generated artifacts.
- Keep local setup and automated checks lightweight and reproducible.
- Store credentials in environment variables or a secret manager, never in
  source code or notebooks.

## Repository boundaries

- `backend/app/services/` — document extraction, cleaning, chunking,
  embeddings, and pipeline orchestration.
- `backend/app/rag/` — Qdrant storage, retrieval, and remote grounded answer
  generation.
- `backend/app/core/` — environment-backed configuration.
- `backend/app/api/` — FastAPI routes, request/response schemas, service
  dependencies, request limits, and bounded in-memory conversations.
- `backend/app/api/schemas/` — typed API request and response contracts.
- `backend/app/generation/` — reserved for future generation components that
  are separate from retrieval orchestration.
- `notebooks/` — Colab-oriented experiments; reusable production logic belongs
  in Python modules rather than notebook-only code.
- `scripts/` — metadata validation and explicit ingestion command.

Phases 2 and 3 use Qdrant and BAAI/bge-m3 behind replaceable interfaces.
Query embeddings reuse the Phase 2 service, whose model dependency is optional
and whose weights load only when embedding is explicitly requested. Retrieval
does not determine whether a narration is authentic. Phase 4 uses a provider-
agnostic OpenAI-compatible HTTP client for remote generation; credentials are
environment-only and no local generation weights are loaded.

## Phase 2 boundaries and limitations

- Root requirements include lightweight PDF extraction and Qdrant local mode.
- `FlagEmbedding` is optional and is not installed or invoked by tests.
- Scanned PDFs are rejected when they have no selectable text. OCR is not
  implemented.
- Repeated headers and footers are not removed automatically because they
  cannot yet be identified reliably.
- Chapter boundaries are respected when present in metadata or supplied text
  segments; there is no general-purpose heading detector.
- Ingestion checks both source and document rights before reading the input
  document or starting extraction, artifact writes, embedding, or vector
  operations. The test-only `synthetic_test_fixture` marker requires an
  explicit library opt-in and is not exposed by the production CLI.
- Local Qdrant data persists under its configured path and can be reopened by
  a separate client. Existing collection dimensions are checked at
  initialization; they are not silently changed.

## Phase 3 boundaries and limitations

- Retrieval accepts Arabic, French, and mixed-language queries with
  conservative Unicode normalization; it does not rewrite source text.
- Qdrant similarity scores are preserved. Deduplication, overlap suppression,
  and source diversity are heuristics, not historical-reliability judgments.
- Missing bibliographic or page provenance is explicitly surfaced rather than
  fabricated.
- The included evaluation set and in-memory smoke mode are synthetic. No
  historical retrieval-quality or authenticity claim can be drawn from them.
- Human-verified Seerah relevance labels remain future work.

## Phase 4 boundaries and limitations

- Generation consumes only Phase 3 evidence and does not access the vector
  index or embedding model directly.
- The remote client uses `{LLM_API_URL}/chat/completions`, bounded retries for
  transient transport/HTTP failures, and safe error messages. It never logs or
  returns API credentials.
- The service returns a localized insufficient-evidence response without
  invoking the remote model when retrieval is empty, weak, or lacks minimum
  traceability.
- Citations are structured server-side references to retrieved evidence IDs;
  unsupported IDs from the model are rejected. Unknown page/volume fields stay
  unknown.
- Arabic-script Darija and common Latin transliteration detection are
  heuristic. Explicit `language="darija"` and the API code `"ary"` are
  available; naturalness and factual quality require real-model human review.
- No live Colab endpoint has been exercised by automated tests; CI uses mocks.

## Phase 5 boundaries and limitations

- FastAPI endpoints reuse the existing retrieval and answer-generation
  services; BGE-M3 and remote LLM dependencies initialize lazily.
- API language codes are `ar`, `ary`, `fr`, and `en`; the generation service
  retains `darija` as a backward-compatible alias.
- Conversation history is bounded in-memory storage and is lost on restart;
  no authentication or persistent database is provided.
- `API_MAX_CONVERSATIONS` bounds process-local histories with deterministic
  least-recently-used eviction; `API_MAX_MESSAGES_PER_CONVERSATION` retains the
  newest complete user/assistant exchanges. Store operations are thread-safe
  within one process, but data is not shared among workers or instances.
- Conversation history has no TTL or automatic expiration. Deletion or
  capacity eviction makes an ID unavailable; no background cleanup task is
  used.
- Chat request limits, configurable CORS, generic errors, and request timeouts
  are implemented. Timed-out synchronous work may continue in its worker
  thread until the configured upstream timeout; requests are serialized to
  avoid duplicate lazy model loads.
- Automated API tests use synthetic evidence and a fake LLM. They do not prove
  answer quality or historical accuracy.


## Phase 6 — Remote Shamela MCP retrieval

The default provider is the remote read-only Shamela MCP provider. Set `RETRIEVAL_PROVIDER=qdrant` to opt into the local/remote Qdrant provider. The provider uses MCP initialization, tool discovery and `tools/call` over HTTP; it does not assume undocumented tool names or argument schemas. Search-tool selection is based on the advertised tool catalogue, and unsupported required arguments cause a safe retrieval error. Only bounded query results are processed; complete-book export, local mirroring and corpus caching are out of scope. Returned source metadata is preserved where present and is never inferred. The existing answer-generation layer treats retrieved content as untrusted evidence and retains its citation validation. Qdrant remains selectable with `RETRIEVAL_PROVIDER=qdrant`; BGE-M3 is loaded only in that mode.


## Phase 7 — Web interface

The browser client is a dependency-free HTML/CSS/JavaScript application. It consumes `/health`, `/api/v1/chat`, and conversation deletion. Arabic and Moroccan Darija use RTL; French and English use LTR. Citations display only API-returned metadata and safe HTTP(S) URLs. Model output is rendered as text, never interpreted as HTML. Conversation IDs stay in page memory. The unauthenticated API is supported for local development only; public deployment requires access control.
