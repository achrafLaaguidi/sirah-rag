# Development roadmap

The repository is developed strictly phase by phase. A phase may start only
after its prerequisites and acceptance criteria are verified and the user
explicitly authorizes that phase. Do not start a later phase automatically.
Keep local work lightweight; use Colab and Drive for heavy processing.

## CI automation status

The initial GitHub Actions workflow is introduced by a dedicated pull request.
It becomes operational on `master` only after that workflow is merged. It is
intended to run for pull requests targeting `master`, pushes to `master`, and
manual dispatches. Checks include root requirements installation, the test
suite, source catalog validation when its validator exists, Python compilation,
schema/metadata tests, and diff whitespace. Local equivalents are documented
in the README. A missing or unreported GitHub check is not a passing check.

## Phase 0 — Repository initialization and project structure

- **Objective:** Establish lightweight repository structure, initial
  documentation, safe defaults, and Colab/Drive conventions.
- **Dependencies:** None.
- **Acceptance criteria:**
  - Requested directories, placeholders, and configuration files exist.
  - Copilot instructions describe the objective, architecture principles,
    development workflow, security, citations, phase rules, and compute limits.
  - README, architecture, roadmap, and source policy accurately describe
    planned—not yet implemented—behavior.
  - Secrets, large data, models, embeddings, and vector artifacts are ignored;
    `.env.example` remains trackable.
  - Python project configuration is syntactically valid and the repository
    contains no real secrets or copyrighted books.
  - Git status contains only intentional Phase 0 additions/changes.

## Phase 1 — Source policy operationalization and corpus planning

- **Objective:** Establish an auditable source candidate catalog, classification
  system, metadata schemas, validation utilities, and lawful acquisition
  procedure without downloading or processing book content.
- **Dependencies:** Phase 0 complete and explicitly authorized.
- **Acceptance criteria:**
  - All five source categories and required bibliographic fields are defined.
  - The initial eight requested classical works are cataloged as candidates;
    unknown details and unverified bibliography/rights are explicit.
  - Source, document, and future chunk schemas preserve identity, edition,
    provenance, and source-location information.
  - Catalog and JSON metadata validators reject malformed, incomplete, invalid,
    and duplicate records with non-zero exit status.
  - No source content is acquired or ingested until an exact edition and
    applicable rights are verified; source files remain outside Git.
  - Corpus processing, OCR, chunking, and embeddings are not implemented.

## Phase 2 — Document ingestion and metadata

- **Objective:** Build a reproducible path to extract permitted documents and
  retain source and location metadata.
- **Dependencies:** Phase 1.
- **Acceptance criteria:**
  - Ingestion handles the approved input formats and reports unsupported or
    failed documents explicitly.
  - Extracted records preserve provenance, language, and page/section
    references.
  - Tests use small synthetic or openly licensed fixtures, not restricted books.

## Phase 3 — Chunking and corpus preparation

- **Objective:** Produce appropriately sized, traceable text chunks for
  retrieval.
- **Dependencies:** Phase 2.
- **Acceptance criteria:**
  - Chunking preserves source identifiers and source locations.
  - Arabic and French text are not corrupted by normalization.
  - Chunk output is deterministic and validated on small fixtures.

## Phase 4 — Embeddings and vector index

- **Objective:** Generate embeddings and construct a replaceable retrieval
  index using Colab for resource-intensive work.
- **Dependencies:** Phase 3.
- **Acceptance criteria:**
  - Embedding/index configuration and provenance are recorded.
  - Index artifacts are stored outside Git, with a reproducible export/import
    procedure.
  - A small evaluation fixture verifies indexing and retrieval.

## Phase 5 — Retrieval evaluation

- **Objective:** Measure retrieval quality for representative Arabic and French
  Seerah questions.
- **Dependencies:** Phase 4.
- **Acceptance criteria:**
  - Evaluation data has source-grounded expected evidence.
  - Retrieval metrics and known limitations are documented.
  - No unsupported quality claims are made from unmeasured results.

## Phase 6 — Grounded answer generation

- **Objective:** Generate answers from retrieved evidence with explicit,
  inspectable citations and careful treatment of disputed narrations.
- **Dependencies:** Phase 5.
- **Acceptance criteria:**
  - Answers cite traceable source passages and locations.
  - Insufficient evidence is surfaced rather than invented.
  - Citation correctness and faithfulness are evaluated on a small test set.

## Phase 7 — Backend API

- **Objective:** Expose validated retrieval and generation workflows through a
  documented API.
- **Dependencies:** Phase 6.
- **Acceptance criteria:**
  - Request/response contracts, errors, configuration, and health behavior are
    tested and documented.
  - Security controls and secret handling are reviewed.

## Phase 8 — Web interface

- **Objective:** Deliver a usable Arabic/French interface for questions,
  citations, and educational content generation.
- **Dependencies:** Phase 7.
- **Acceptance criteria:**
  - Core user flows work accessibly in both supported languages.
  - Citations can be inspected and interface behavior is tested.

## Phase 9 — Hardening and release

- **Objective:** Validate the integrated system, operational guidance, and
  release readiness.
- **Dependencies:** Phase 8.
- **Acceptance criteria:**
  - Automated checks, documentation, deployment configuration, and data
    governance are reviewed.
  - Known limitations and supported source/model configurations are published.
  - No secrets or unauthorized source content are included in release artifacts.

## Phase completion procedure

For each authorized phase, verify the prior phase and its criteria first,
implement only the current phase, run relevant checks, verify each acceptance
criterion, and update this roadmap and related documentation. Report modified
files, implemented features, executed tests and results, criterion status,
remaining issues, phase status, and exact instructions for the next phase.
