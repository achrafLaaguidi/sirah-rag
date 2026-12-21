# Seerah RAG

Seerah RAG is an open-source retrieval-augmented generation (RAG) assistant
focused on the Prophetic Biography (السيرة النبوية). It is intended to help
people explore trusted Seerah materials and produce educational content with
clear, traceable citations.

## Objectives

- Organize trusted Seerah books and documents for search and retrieval.
- Answer questions with citations to the source material.
- Support Arabic and French initially.
- Generate educational summaries and scripts for social media.
- Keep source provenance, copyright, and disputed narrations visible.

## Planned features

- Document ingestion, metadata, chunking, and citation-preserving retrieval.
- A backend API and a web interface.
- Evaluation of retrieval and answer quality.
- Colab notebooks for computationally intensive work, with Google Drive for
  persistent documents, datasets, and generated artifacts.

These are project goals, not features implemented in the current repository.
The RAG pipeline, API, and frontend have not been implemented.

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

- `backend/` — planned API, services, schemas, retrieval, and generation code.
- `data/sources/source_catalog.yaml` — initial candidate-source catalog;
  bibliographic identity and rights remain unverified.
- `data/schemas/` — source, document, and future chunk metadata schemas.
- `data/` — source documents and derived corpus data are not tracked.
- `docs/` — architecture, roadmap, and source-use policy.
- `notebooks/` — staged Colab-oriented workflows.
- `scripts/` — metadata validation and future data utilities.
- `frontend/` — planned web client.

## Development roadmap

Work proceeds one phase at a time. See [docs/roadmap.md](docs/roadmap.md) for
objectives, dependencies, and acceptance criteria. Phase 0 initialized the
repository; Phase 1 establishes source metadata only. Phase 2 must not begin
without explicit authorization.

## Setup

Phase 1 adds source metadata and validation utilities. No books have been
acquired or ingested, and no application server or frontend is available yet.

1. Clone the repository.
2. Create and activate a Python virtual environment using your preferred tool.
3. Install the lightweight project dependencies:

   ```sh
   python3 -m pip install -r requirements.txt
   ```

4. Copy `.env.example` to `.env` only when local configuration is needed. Never
   commit `.env` or real credentials.
5. Use Google Colab and Google Drive for future heavy computation and corpus
   persistence.
6. Validate the candidate catalog with `python3 scripts/validate_source_catalog.py`.
   Validate a JSON metadata record with
   `python3 scripts/validate_metadata.py --type source path/to/record.json`
   (replace `source` with `document` or `chunk` as appropriate).

## Continuous integration

The GitHub Actions workflow runs for pull requests targeting `master`, pushes
to `master`, and manual dispatches. It installs the root requirements, runs
`make test`, validates the source catalog when its validator is present,
compiles Python sources, exercises schema and metadata tests, and checks
patch whitespace. A failed step identifies the check to reproduce and fix;
inspect its logs in the pull request's **Checks** tab.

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
