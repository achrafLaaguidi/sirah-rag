# Architecture

## Status

Phase 2 implements a local, restartable document-to-vector pipeline. The
repository still has no answer-generation API or frontend. The source catalog
remains a research index: only inputs with explicitly verified usage rights
may be ingested.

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
5. **Retrieval and evaluation** — retrieve filtered evidence and measure
   representative Arabic/French retrieval and citation traceability.
6. **Grounded answer generation** — provide retrieved passages to a configured
   model, require citations, and surface uncertainty instead of inventing facts.
7. **Backend and web interface** — expose validated workflows and support
   Arabic/French questions, source inspection, and educational-content flows.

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
- `backend/app/rag/` — Qdrant storage and later retrieval abstractions.
- `backend/app/core/` — environment-backed configuration.
- `backend/app/api/` — future HTTP routes.
- `backend/app/schemas/` — future typed API schemas.
- `backend/app/generation/` — future grounded generation interfaces.
- `notebooks/` — Colab-oriented experiments; reusable production logic belongs
  in Python modules rather than notebook-only code.
- `scripts/` — metadata validation and explicit ingestion command.

Phase 2 uses Qdrant and BAAI/bge-m3 behind replaceable interfaces. The
embedding model dependency is optional and weights load only when embedding is
explicitly requested.

## Phase 2 boundaries and limitations

- Root requirements include lightweight PDF extraction and Qdrant local mode.
- `FlagEmbedding` is optional and is not installed or invoked by tests.
- Scanned PDFs are rejected when they have no selectable text. OCR is not
  implemented.
- Repeated headers and footers are not removed automatically because they
  cannot yet be identified reliably.
- Chapter boundaries are respected when present in metadata or supplied text
  segments; there is no general-purpose heading detector.
