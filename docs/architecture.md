# Architecture (planned)

## Status

This document describes the intended high-level design. Phases 0 and 1 provide
repository scaffolding, source metadata schemas, a candidate catalog, and
lightweight validation only. No source documents have been acquired or
processed. There is no running application, API, retrieval pipeline, model
integration, or frontend feature yet.

## Logical components

1. **Source catalog and ingestion** — register candidate sources using
   `data/schemas/source.schema.json`; clear rights before acquisition, then
   retain edition metadata, provenance, language, and location through future
   extraction using `data/schemas/document.schema.json`.
2. **Processing and chunking** — normalize extracted text conservatively and
   create bounded passages without losing source-location metadata.
3. **Indexing and retrieval** — create embeddings and a vector index in a
   controlled Colab workflow; retrieve relevant passages for a query.
4. **Answer generation** — provide retrieved passages to a configured model,
   require grounded answers, and expose citations. Do not present unsupported
   claims as source-backed facts.
5. **Backend API** — later provide validated request/response schemas and
   coordinate retrieval and generation.
6. **Web interface** — later support Arabic and French questions, answers,
   source inspection, and educational-content workflows.
7. **Evaluation** — maintain representative questions and assess retrieval,
   citation traceability, language quality, and faithfulness.

## Data flow

Permitted source -> catalog and extraction -> processed text with provenance ->
chunks with stable source references -> embeddings and index -> retrieved
evidence -> generated response with citations -> evaluation and user review.

Every transformation should preserve a link back to its original source and
location. Disputed or uncertain narrations must not be silently presented as
unqualified fact.

The source catalog currently includes eight candidate classical works. Its
unknown and unverified fields are deliberate; a catalog record is not a rights
decision, acquisition record, or authenticity judgment. See
`docs/source-acquisition.md` before acquiring any source.

## Deployment and compute boundaries

- Keep application code, configuration, and small tests in Git.
- Keep source documents, derived corpora, embeddings, vector indexes, and model
  artifacts out of Git unless a later, explicit policy permits a small fixture.
- Use Colab for heavy embedding, model, and large-corpus workloads; use Drive
  for durable storage of documents and generated artifacts.
- Keep local setup and automated checks lightweight and reproducible.
- Store credentials in environment variables or a secret manager, never in
  source code or notebooks.

## Planned repository boundaries

- `backend/app/api/` — future HTTP routes.
- `backend/app/core/` — future settings and shared application concerns.
- `backend/app/schemas/` — future typed API schemas.
- `backend/app/services/` — future orchestration and domain services.
- `backend/app/rag/` — future retrieval and indexing abstractions.
- `backend/app/generation/` — future grounded generation interfaces.
- `notebooks/` — Colab-oriented experiments; keep reusable production logic in
  Python modules rather than notebook-only code.
- `scripts/` — future lightweight corpus utilities.

This is a plan, not a commitment to a specific vector database, model, API
framework, or frontend framework. Select those in the relevant implementation
phase.
