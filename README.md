# Seerah RAG

Seerah RAG is an open-source retrieval-augmented generation (RAG) assistant
focused on the Prophetic Biography (السيرة النبوية). It is intended to help
people explore trusted Seerah materials and produce educational content with
clear, traceable citations.

## Objectives

- Organize trusted Seerah books and documents for search and retrieval.
- Answer questions with citations to the source material.
- Support Modern Standard Arabic, Moroccan Darija, French, and English.
- Generate educational summaries and scripts for social media.
- Keep source provenance, copyright, and disputed narrations visible.

## Implemented in Phase 2

- Rights-gated extraction of selectable PDF and UTF-8 TXT documents.
- Conservative text normalization and deterministic, traceable chunking.
- Optional BAAI/bge-m3 dense embeddings and local/remote Qdrant indexing.
- Synthetic Colab notebook examples for ingestion, chunking, embeddings, and
  vector storage.

## Implemented in Phase 3

- Modular Arabic/French/mixed-query retrieval over Qdrant, reusing the existing
  lazy BGE-M3 embedding interface.
- Validated source/document and available metadata filters, bounded search,
  configurable score thresholds, deterministic ranking, deduplication, and
  traceable evidence with explicit missing-provenance warnings.
- Synthetic retrieval evaluation with Recall@K, Precision@K, MRR@K, and Hit
  Rate@K; synthetic results are smoke checks, not historical accuracy claims.

## Implemented in Phase 4

- Grounded answer-generation service that composes Phase 3 retrieval with a
  configurable, remote OpenAI-compatible chat-completions endpoint.
- Arabic, French, and Moroccan Darija answer language selection, structured
  citations linked to retrieved evidence, and an insufficient-evidence
  response that avoids calling the remote model.
- Deterministic mocked client/retrieval tests; no local LLM inference or live
  endpoint is required for tests.

## Implemented in Phase 5

- FastAPI REST endpoints for health, multilingual grounded chat, and
  process-local conversation history.
- Arabic (`ar`), Moroccan Darija (`ary`), French (`fr`), and English (`en`)
  request language codes, with structured citations preserved from retrieved
  evidence.
- Input/body limits, restrictive environment-configured CORS, bounded request
  timeouts, safe error responses, and generated OpenAPI/Swagger/ReDoc docs.
- Configurable process-local conversation and message limits, LRU capacity
  eviction, complete-exchange retention, and thread-safe history operations.

## Implemented in Phase 6

- Read-only remote Shamela MCP retrieval as the default provider; local/remote Qdrant remains available by setting `RETRIEVAL_PROVIDER=qdrant`.
- Runtime MCP tool discovery, schema-aware search invocation, bounded passage mapping, and source provenance preservation. No complete books are downloaded or mirrored.

## Implemented in Phase 7

- Responsive, dependency-free browser interface for Arabic, Moroccan Darija, French, and English.
- Grounded chat through the existing API, inspectable citations, source links, retrieval warnings, and insufficient-evidence state.
- RTL/LTR, API health, safe text rendering, and temporary in-page conversations.

## Planned features

- Arabic/French educational summaries and social-media content workflows.
- Google Drive integration for durable corpus and generated-artifact storage.

The source catalog is still not a verified or complete corpus. Phase 2
provides a rights-gated extraction, cleaning, chunking, embedding, and vector
indexing pipeline; Phase 3 adds a retrieval/evaluation layer. Answer
generation is implemented in Phase 4 using an optional remote endpoint, and
Phase 5 exposes those services through a backend HTTP API, with a browser
client in `frontend/`. Conversation history is in memory and is lost when the process
restarts, has no TTL, and is not shared between workers. Retrieval similarity
does not establish historical authenticity or correctness.

## Initial stack

- Python for backend and data preparation.
- Jupyter notebooks and Google Colab for experimentation and heavy processing.
- Google Drive for persistent corpus and generated artifacts.
- A web frontend (technology to be selected in a later phase).
- Docker configuration placeholders for future deployment work.

The local development setup is deliberately lightweight. Do not run large
models, generate embeddings, or process a large corpus on a resource-limited
developer machine.

## Repository map

- `backend/` — ingestion, vector-store, retrieval, remote answer-generation,
  and REST API services.
- `data/sources/source_catalog.yaml` — initial candidate-source catalog;
  bibliographic identity and rights remain unverified.
- `data/schemas/` — source, document, and future chunk metadata schemas.
- `data/` — source documents and derived corpus data are not tracked.
- `docs/` — architecture, roadmap, and source-use policy.
- `notebooks/` — staged Colab-oriented workflows.
- `scripts/` — metadata validation and future data utilities.
- `frontend/` — browser client.

## Development roadmap

Work proceeds one phase at a time. See [docs/roadmap.md](docs/roadmap.md) for
objectives, dependencies, and acceptance criteria. Phase 0 initialized the
repository, Phase 1 established source metadata, Phase 2 implemented the
ingestion-to-index pipeline, Phase 3 added retrieval/evaluation, Phase 4
added remote grounded answer generation, and Phase 5 implements the backend
API.

## Setup

The pipeline accepts only documents whose usage rights are explicitly
verified in both the source catalog and document metadata. No books are
included in Git. The backend API and a browser client ([frontend/README.md](frontend/README.md)) are
available.

1. Clone the repository.
2. Create and activate a Python virtual environment using your preferred tool.
3. Install the lightweight project dependencies:

   ```sh
   python3 -m pip install -r requirements.txt
   ```

4. Copy `.env.example` to `.env` only when local configuration is needed. Never
   commit `.env` or real credentials. See
   [docs/api.md](docs/api.md) for API settings and remote LLM setup.
5. Use Google Colab and Google Drive for future heavy computation and corpus
   persistence.
6. Validate the candidate catalog with `python3 scripts/validate_source_catalog.py`.
   Validate a JSON metadata record with
   `python3 scripts/validate_metadata.py --type source path/to/record.json`
   (replace `source` with `document` or `chunk` as appropriate).
7. For permitted PDF/TXT ingestion, create a document metadata JSON record
   matching `data/schemas/document.schema.json` and run:

   ```sh
   python3 scripts/run_ingestion_pipeline.py \
     --input data/raw/permitted-document.pdf \
     --metadata data/raw/permitted-document.json
   ```

   This ingestion command requires verified rights metadata. BGE-M3 weights
   load only when embeddings are requested; run heavy embedding work in Google
   Colab. Configure paths and Qdrant using the environment variables
   documented in the ingestion and vector-store guides. Do not commit raw or
   generated data.

8. Start the backend API (`make run-api` loads `.env` when it exists; when
   running `uvicorn` directly, add `--env-file .env`):

   ```sh
   make run-api
   ```

   API usage, endpoint contracts, environment variables, and limitations are
   documented in [docs/api.md](docs/api.md).

See [docs/ingestion-pipeline.md](docs/ingestion-pipeline.md),
[docs/chunking-strategy.md](docs/chunking-strategy.md), and
[docs/vector-database.md](docs/vector-database.md), and
[docs/retrieval.md](docs/retrieval.md) for behavior and limitations.

Run the synthetic retrieval smoke evaluation locally without model downloads
or remote services:

```sh
python3 scripts/evaluate_retrieval.py \
  --dataset data/evaluation/synthetic_retrieval.json \
  --synthetic-smoke \
  --k 1 3 5 \
  --output /tmp/seerah-rag-retrieval-report.json
```

Configured evaluation against a real index requires the configured embedding
model and Qdrant collection. Use source-grounded, explicitly human-verified
relevance labels before interpreting metrics as evidence about Seerah search;
synthetic evaluation only verifies the pipeline wiring.

### Remote answer generation

The answer service requires a reachable OpenAI-compatible API, but the
repository does not run local LLM weights or require a GPU. Copy `.env.example`
to `.env`, then set `LLM_API_URL` to the endpoint's base URL (for example
`https://host.example/v1`), `LLM_API_KEY`, and `LLM_MODEL`. The client sends
`POST {LLM_API_URL}/chat/completions`. Set `LLM_TIMEOUT`, `LLM_MAX_TOKENS`,
`LLM_TEMPERATURE`, `LLM_MAX_RETRIES`, and `LLM_RETRY_BACKOFF_SECONDS` as
needed. Never commit `.env`; keep the API key in a local environment or secret
manager. CI uses mocks and does not contact a live service.

For Google Colab, start the user's compatible API server in Colab, expose its
HTTP endpoint through an authorized tunnel, and set that temporary base URL
in the backend's local environment. Colab runtimes and tunnel URLs can expire
or change; reconnect and update local configuration when that happens. Do not
put API keys or tunnel credentials in notebooks, source, or this example
configuration. Review Darija quality manually with the synthetic language
fixtures and trusted human reviewers; no real Colab or Darija quality
evaluation is claimed.

Remote Shamela retrieval is the default (`RETRIEVAL_PROVIDER=shamela`); the endpoint and bounded request settings are documented in `.env.example` and [docs/retrieval.md](docs/retrieval.md). To opt into local/remote Qdrant with BGE-M3, set `RETRIEVAL_PROVIDER=qdrant`. The Shamela adapter is read-only, uses runtime tool discovery, and does not export complete books.

See [docs/answer-generation.md](docs/answer-generation.md) for request,
evidence, citation, retry, and limitation details.

## Continuous integration

The GitHub Actions workflow runs for pull requests targeting `master`, pushes
to `master`, and manual dispatches. Its required checks run on Python 3.11 and
3.12. Each job installs the root requirements, runs `make test`, validates the
source catalog, compiles Python sources, exercises schema and metadata tests,
and checks patch whitespace. These are the Python versions verified in CI;
the project does not claim compatibility with untested Python versions. The
optional `embeddings` extra and model inference are intentionally excluded
from CI. A failed step identifies the check to reproduce and fix; inspect its
logs in the pull request's **Checks** tab.

Run the same checks locally:

```sh
python3 -m pip install -r requirements.txt
make test
python3 -m compileall -q backend scripts
git diff --check
```

When `scripts/validate_source_catalog.py` is available, also run
`python3 scripts/validate_source_catalog.py`. Schema and metadata validation
are covered by the tests.

## License and sources

No books, datasets, model weights, or copyrighted source content are included.
Before adding sources, follow [docs/sources-policy.md](docs/sources-policy.md)
and [docs/source-acquisition.md](docs/source-acquisition.md), and record
provenance and applicable usage rights. The initial catalog is a research
starting point, not a fully verified or complete corpus.
