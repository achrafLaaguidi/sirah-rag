# Development roadmap

The repository is developed strictly phase by phase. A phase may start only
after its prerequisites and acceptance criteria are verified and the user
explicitly authorizes that phase. Do not start a later phase automatically.
Keep local work lightweight; use Colab and Drive for heavy processing.

## CI automation status

The initial GitHub Actions workflow was introduced by a dedicated pull request
and is operational on `master`. It runs for pull requests targeting `master`,
pushes to `master`, and manual dispatches. The Python 3.11 and 3.12 jobs install
root requirements and run the test suite, source catalog validation, Python
compilation, schema/metadata tests, and diff whitespace checks. Local
equivalents are documented in the README. A missing or unreported GitHub check
is not a passing check.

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
  - At Phase 1 completion, corpus processing, OCR, chunking, and embeddings
    were not implemented.

## Phase 2 — Automated ingestion, chunking, and vector indexing

- **Objective:** Transform rights-cleared PDFs and UTF-8 text files into
  reproducible, traceable chunks and a Qdrant vector index.
- **Dependencies:** Phase 1 complete and explicitly authorized.
- **Acceptance criteria:**
  - Selectable PDF and UTF-8 text extraction reports errors and preserves page
    locations; scanned-PDF OCR is explicitly unsupported.
  - Conservative normalization preserves Arabic diacritics, punctuation,
    paragraph boundaries, and a raw extraction audit record.
  - Deterministic chunking preserves source/document identity, chapter and
    page locations, ordering, and stable identifiers.
  - Embeddings are produced by configurable BAAI/bge-m3 only when explicitly
    requested; ordinary tests do not load or download model weights.
  - Local/remote Qdrant indexing supports stable upserts, payload filtering,
    retrieval, and inspection without an external server in tests.
  - Pipeline restartability and end-to-end traceability are tested with
    synthetic fixtures and mocked embeddings.
  - Unauthorized source files and large generated datasets remain outside Git;
    small, clearly labeled synthetic fixtures are permitted for tests.

## Phase 3 — Retrieval and evaluation

- **Objective:** Retrieve traceable, filtered evidence from the Phase 2 Qdrant
  index and provide a reproducible evaluation interface for Arabic, French,
  and mixed-language queries.
- **Dependencies:** Phase 2 complete and explicitly authorized.
- **Acceptance criteria:**
  - Query validation and conservative Unicode normalization preserve Arabic
    diacritics and leave historical source text unchanged.
  - Query embeddings reuse the lazy Phase 2 embedding service and verify vector
    dimensions; tests never download model weights.
  - Bounded Qdrant search supports validated source, document, and available
    metadata filters plus score thresholds.
  - Stable ranking preserves original scores and provides configurable
    deduplication, overlap suppression, and source diversity.
  - Evidence preserves citation and source metadata and marks missing
    provenance without inventing fields.
  - Evaluation schema and small synthetic dataset are validated; synthetic
    labels are not represented as historical ground truth.
  - Recall@K, Precision@K, MRR@K, and Hit Rate@K handle empty/no-hit cases and
    produce reproducible reports; unverified cases are excluded.
  - Automated tests cover synthetic end-to-end retrieval and failure handling;
    notebooks and retrieval documentation explain execution and limitations.
  - No claim about historical retrieval quality is based on synthetic metrics.

## Phase 4 — Grounded answer generation

- **Objective:** Generate Arabic, French, and Moroccan Darija answers from
  Phase 3 retrieved evidence through a configurable remote OpenAI-compatible
  endpoint, with explicit citations and careful treatment of disputed
  narrations.
- **Dependencies:** Phase 3.
- **Acceptance criteria:**
  - Remote client uses the configured endpoint, model, key, timeout, token
    limit, temperature, and bounded transient retries; errors never expose
    credentials and tests never contact a live endpoint.
  - Arabic, French, Arabic-script Darija, and Latin-transliterated Darija
    prompts are supported, with explicit language override and documented
    detection limitations.
  - Generation reuses the Phase 3 retriever and its evidence only; it performs
    no duplicate embedding or Qdrant work.
  - Missing evidence or weak/untraceable evidence returns an insufficient-
    evidence response without a remote model call.
  - Structured citations refer only to returned evidence; unknown source,
    edition, volume, and page fields remain unavailable rather than guessed.
  - Conflicting-source and uncertainty information is returned explicitly.
  - Synthetic language fixtures and citation validation criteria are
    documented and are not represented as historical ground truth or human
    reviewed.
  - Tests cover remote HTTP failures, retries, redaction, input validation,
    grounding, citations, language routing, and no-live-call behavior.
  - No local LLM/GPU requirement is introduced; remote endpoint and Colab
    session limitations are documented.

## Phase 5 — Backend API

- **Objective:** Expose validated retrieval and generation workflows through a
  documented FastAPI REST API without duplicating Phase 3 or Phase 4 logic.
- **Dependencies:** Phase 4.
- **Acceptance criteria:**
  - Health, multilingual chat, and conversation get/delete endpoints expose
    typed request/response contracts and safe errors.
  - Arabic (`ar`), Darija (`ary`), French (`fr`), and English (`en`) are passed
    to the existing answer-generation service; insufficient evidence remains
    explicit.
  - Citations retain source, chunk, location, quote, and provenance fields from
    the existing retrieval/generation response without fabricated metadata.
  - Request and body limits, request timeouts, restrictive configurable CORS,
    and secret-safe logging/error responses are tested.
  - Conversation history is bounded in-memory storage; process restart loss is
    documented.
  - FastAPI OpenAPI, Swagger UI, and ReDoc are available and documented.
  - API tests use fake retrieval and model clients; tests do not load models or
    make external requests.
  - No frontend, authentication, persistent database, or production deployment
    is introduced in this phase.

## Phase 5.1 — Hardening

- **Objective:** Verify local Qdrant persistence across client lifecycles and
  harden the Phase 2 source-rights gate against accidental test-fixture use.
- **Dependencies:** Phase 5.
- **Acceptance criteria:**
  - A local Qdrant collection is created in temporary storage, populated,
    closed, reopened by a new client, and verified for point count, search
    results, and source/document payload provenance.
  - Reopening with incompatible vector dimensions fails clearly; all clients
    are closed even when assertions fail.
  - Rights tests cover unverified source rights, incomplete source
    verification, unverified document rights, and an explicitly rights-cleared
    source/document pair.
  - Rejected inputs are proven to stop before source-document reads or
    extraction, artifact writes, embedding, and vector-store operations.
  - `synthetic_test_fixture` is rejected by default and in the production CLI;
    only an explicit test-only library opt-in allows generated test fixtures.
  - Current real catalog entries remain unapproved until their exact edition
    and intended-use rights are independently verified.
  - Documentation and offline tests describe persistence and rights limits;
    no source documents, model weights, or external services are used.

### Part 3 — Conversation limits and concurrency

- **Objective:** Verify and document bounded process-local conversation
  history, deterministic eviction/retention, API behavior, and thread safety.
- **Dependencies:** Phase 5.1 Parts 1 and 2 merged and verified; explicitly
  authorized.
- **Acceptance criteria:**
  - API configuration controls a positive maximum conversation count and a
    minimum of two retained messages per conversation.
  - Conversation capacity uses deterministic LRU eviction; tests cover
    limit-minus-one, limit, and limit-plus-one behavior.
  - Message retention preserves the newest complete user/assistant exchanges
    in order without exceeding the configured cap.
  - Conversation store access, atomic exchanges, snapshots, deletion, and
    concurrent creation/message updates are covered with deterministic
    synchronization and no real-time sleeps.
  - An in-flight operation cannot recreate an existing conversation deleted or
    evicted before its response is stored.
  - API tests cover limits, unknown IDs, deletion, request validation, and
    safe structured errors.
  - TTL is not introduced; documentation states that records persist until
    deleted/evicted or process restart.
  - Documentation describes process-local and multi-worker limitations;
    no database, authentication, Phase 6 UI, or external model/service is
    introduced.

### Part 4 — Python CI matrix and final repository audit

- **Objective:** Verify the declared lightweight dependency set and required
  checks on Python 3.11 and 3.12, then record the final technical audit.
- **Dependencies:** Parts 1–3 merged, synchronized, and passing their
  documented checks.
- **Acceptance criteria:**
  - The same dependency installation, test suite, source catalog validation,
    Python compilation, and whitespace check run for Python 3.11 and 3.12.
  - Source, document, and chunk metadata schema validation remains covered by
    the tests on both Python versions.
  - Setup instructions, configuration, API behavior, conversation limits,
    and process-local storage limitations match the implementation.
  - Rights checks remain mandatory before ingestion; no unverified source,
    source document, real credential, or generated artifact is added.
  - Request limits, CORS, error handling, logging, and the lack of API
    authentication are documented accurately; public exposure requires
    appropriate access control.
  - The supported pipeline remains source preparation, rights validation,
    ingestion, chunking, embeddings, Qdrant, retrieval, grounded generation,
    and FastAPI; no Phase 6 work is included.
  - Documentation distinguishes CI-tested Python versions from untested
    versions and records remaining limitations without claiming broader
    compatibility than the checks establish.

## Phase 6 — Real corpus and live RAG integration

- **Objective:** Acquire only rights-cleared editions, exercise the existing
  extraction-to-Qdrant pipeline on real documents, and validate grounded
  multilingual API behavior with a temporary remote model.
- **Dependencies:** Phase 5.1 complete; exact-edition reuse rights and
  ordinary file access independently verified; authorized Colab runtime and
  temporary endpoint available for live inference.
- **Acceptance criteria:**
  - Acquisition metadata records a direct source, file, edition match,
    checksum, and truthful status for each attempted catalog entry.
  - Only rights-cleared source/document pairs pass the ingestion gate; source
    files and restricted derivatives remain outside Git.
  - PDF/TXT extraction, Arabic text preservation, chunk metadata, real BGE-M3
    embeddings, Qdrant persistence, and incremental re-indexing are verified
    on an actual permitted corpus.
  - Human-reviewed retrieval judgments produce real Recall@K, Precision@K,
    MRR, and Hit Rate results, clearly scoped to acquired editions and content.
  - The temporary Colab model endpoint is authenticated and compatible with
    the existing remote client; Arabic, Darija, French, English, timeout,
    invalid-token, and health checks are actually run and recorded.
  - An opt-in local HTTP workflow records real retrieval/citation/latency
    results and requires human review for evidence support.
  - No historical accuracy or broad corpus-coverage claim is made beyond the
    acquired, evaluated material.
  - No frontend or Phase 7 content-generation workflow is included.

The eight candidate Turath pages have direct PDF links for volume 1, but the
file host returned HTTP 403 to read-only checks from this environment. No file
was downloaded; all eight candidates remain rights-unverified. Phase 6 remains
blocked until a permitted corpus and live Colab runtime are available.

### Phase 6 authorized text-preparation subtask

- **Objective:** Provide a rights-gated local workflow for page-aligned Arabic
  text, provenance-preserving chunks, coverage reports, and searchable PDFs.
- **Dependencies:** Phase 5.1 complete; exact-edition rights and source terms
  must be verified before processing any real book.
- **Acceptance criteria:**
  - Turath inspection is limited to one ordinary HTML page and records
    structure/navigation only; full-book crawling remains disabled unless
    separately authorized.
  - Local page exports are checked against the source-rights gate before
    source text is read.
  - Raw and normalized Arabic text, source page indexes, printed-page labels,
    volume, URL, and section metadata are preserved independently.
  - Missing, duplicate, failed, and unverified page coverage is reported;
    completeness is never inferred without a user-supplied expected-page list.
  - Existing chunk/document schemas are reused and page provenance is retained.
  - Searchable PDFs use embedded licensed Arabic fonts and the exact behavior
    is tested; generated book material remains outside Git.
  - Existing catalog entries stay unverified unless independently cleared;
    this subtask does not imply a real book was acquired or processed.

## Phase 7 — Educational content generation

- **Objective:** Support grounded educational summaries and social-media
  scripts based on retrieved Seerah evidence.
- **Dependencies:** Phase 4.
- **Acceptance criteria:**
  - Generated content retains traceable citations and distinguishes quotations,
    translations, paraphrases, and model-generated explanations.
  - Disputed narrations and insufficient evidence are surfaced for review.
  - Arabic/French output quality and source fidelity are evaluated before
    publishing workflows are offered.

## Phase 8 — Hardening and release

- **Objective:** Validate the integrated system, operational guidance, and
  release readiness.
- **Dependencies:** Phases 5, 6, and 7.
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
