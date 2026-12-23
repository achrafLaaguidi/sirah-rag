# Ingestion pipeline

## Status and rights gate

The pipeline handles a `.pdf` with selectable text or a UTF-8 `.txt` file. The
optional acquisition CLI can download cataloged files only after rights and
ordinary host access are explicitly cleared; it does not scrape sites, bypass
access controls, perform OCR, or approve a source's rights. Before use, verify
the exact edition and usage rights as described in
[source-acquisition.md](./source-acquisition.md).

Both the source catalog and document metadata must explicitly record a cleared
status (`public_domain_verified`, `license_verified`, `permission_granted`, or
the test-only `synthetic_test_fixture`). The catalog's
`verification_status` must be `rights_verified`. Rights are checked before
the input document is opened, hashed, extracted, or written to generated
artifacts, and before embeddings or vector-store operations begin.

`synthetic_test_fixture` is not actual copyright clearance. It is rejected by
default and is accepted only when a test explicitly constructs
`IngestionPipeline(allow_synthetic_test_fixtures=True)`. The production
`scripts/run_ingestion_pipeline.py` command does not expose or set this
test-only option. Use one of the real cleared statuses for an actual source.
Existing catalog candidates remain `not_verified` and cannot be ingested
without independent rights verification for the exact edition and intended
use.

## Input metadata

Supply a JSON document record conforming to
`data/schemas/document.schema.json` with `--metadata`. The referenced
`source_id` must exist in the validated catalog. Missing facts remain
`unknown`; the pipeline does not infer editions, authors, or dates. The source
catalog supplies author and source category, while the document record carries
title, edition, language, volume, page, chapter, and provenance data. Those
bibliographic values are retained in the raw extraction manifest and chunk
metadata.

## Stages and artifacts

`scripts/run_ingestion_pipeline.py` runs these independent services in order:

1. Validate document metadata, source catalog, and cleared rights. This gate
   runs before reading or hashing the source document.
2. Extract TXT as UTF-8 or PDF selectable text. PDF page numbers are retained;
   TXT page locations are marked `unknown`.
3. Store the unmodified extracted text in
   `data/processed/raw_extractions/<document_id>.json`.
4. Normalize Unicode to NFC and conservatively normalize whitespace. Arabic
   punctuation, diacritics, paragraph breaks, and historical wording are kept.
5. Produce stable, ordered chunks and validate them against
   `data/schemas/chunk.schema.json`.
6. Write JSONL chunk records under `data/chunks/`.
7. Generate BGE-M3 vectors and upsert the vectors with chunk metadata into
   Qdrant.
8. Write an ingestion report under `data/processed/reports/`.

All generated artifacts and Qdrant local data are ignored by Git. Stable chunk
IDs and deterministic Qdrant point IDs make a rerun an upsert rather than a
duplicate insert. If a batch fails midway, rerun the same input after fixing
the error; existing point IDs are replaced in place.

## Local and Colab execution

Run lightweight tests and validation locally. To process a permitted document:

```sh
python3 scripts/run_ingestion_pipeline.py \
  --input /path/to/permitted-document.pdf \
  --metadata /path/to/document-metadata.json \
  --max-chunk-chars 1800 \
  --overlap-chars 200
```

`FlagEmbedding` is optional. Install it with `python3 -m pip install '.[embeddings]'`
only in an environment intended for embeddings. The BAAI/bge-m3 weights are
loaded lazily on the first `embed()` call, not by imports or unit tests. Use
Google Colab and Google Drive for model weights, large corpora, and durable
generated artifacts. Keep model and data paths configurable with the
environment variables documented in the README.

After confirming rights for the exact edition and confirming the host permits
ordinary downloads, set the source's catalog `copyright_status` and
`verification_status` to evidence-backed cleared values, set
`acquisition.download_status` to `available`, and run:

```sh
python3 scripts/acquire_sources.py --source-id ibn_hisham_sirah
```

The command records a local report at `data/raw/acquisition-report.json` and
stores files under `data/raw/downloaded_books/`. These paths are ignored by
Git. A source marked `requires_manual_access`, including any direct link that
returns HTTP 403, is not fetched. The current eight catalog entries are not
rights-cleared and must not be passed to ingestion.

## Known limitations

- Scanned/image-only PDFs fail clearly; OCR is not implemented.
- Repeated header/footer removal is intentionally omitted because reliable
  detection is document-specific.
- Chapter/section boundaries supplied by metadata or segments are respected,
  but headings are not automatically classified.
- PDF structural text-extraction errors are reported; extraction is not a
  substitute for proofreading Arabic scans or verifying narration authenticity.
- BGE-M3 and Qdrant are adapters. Unit tests mock embeddings; local Qdrant
  tests exercise an isolated in-process database, not a deployed service.
