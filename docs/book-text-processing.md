# Authorized book text processing

## Status and rights boundary

This workflow processes only locally supplied page text after the existing
source catalog verifies rights for the exact edition and intended use. The
current eight catalog entries remain `not_verified`; processing any of them
will fail until independently verified evidence is recorded. Do not change
their status based only on public page access, a historical author, or a
download link.

The Turath inspector performs one ordinary HTML request and reports only
page-structure and navigation metadata. It does not extract or save book text.
No terms-of-use or rights statement was found during the documented inspection,
so automated full-book Turath retrieval and pagination are not implemented.

## Page-export input

Provide a UTF-8 JSONL file obtained through an authorized local route. Each
non-empty line is one record. Keep source page indexes and printed page
numbers separate; a URL query parameter is not automatically a printed page
number.

```json
{"source_id":"ibn_hisham_sirah","volume":1,"source_page_index":3,"printed_page_number":"unknown","page_url":"https://turath.io/book/23833?page=3","chapter_or_section":"unknown","raw_text":"نص عربي تجريبي لا يمثل اقتباسًا من كتاب."}
```

Required fields are `source_id`, `source_page_index`, `page_url`, and
`raw_text`. `volume` and `printed_page_number` accept a known value or
`unknown`; `chapter_or_section` defaults to `unknown`. A failed page must use
`extraction_status: "failed"` and provide a `failure_reason`, rather than
omitting the failure.

For completeness checks, provide a separate expected-page manifest whose page
indexes were verified by the operator against an authorized source:

```json
{
  "source_id": "ibn_hisham_sirah",
  "volumes": [
    {"volume": 1, "page_indexes": [1, 2, 3]}
  ]
}
```

Without this manifest, the tool reports internal index gaps but labels total
coverage unverified. A supplied expected-page list is not independently
verified by the tool. Missing indexes, duplicate indexes/URLs/content, and
failed pages keep the book status incomplete.

## Commands

Inspect one public Turath page without extracting its text:

```sh
python3 scripts/process_authorized_book_text.py inspect-turath \
  --source-id ibn_hisham_sirah \
  --page-index 3
```

Check whether full-book retrieval is enabled (currently it is not):

```sh
python3 scripts/process_authorized_book_text.py turath-status
```

Dry-run a local export, reporting page order, volume ranges, gaps, duplicates,
failures, and coverage:

```sh
python3 scripts/process_authorized_book_text.py process \
  --source-id ibn_hisham_sirah \
  --input /secure/local/path/ibn_hisham_pages.jsonl \
  --expected-pages /secure/local/path/ibn_hisham_expected_pages.json \
  --output-dir data/processed/extracted_text/ibn_hisham_sirah \
  --dry-run
```

Process a rights-cleared local export:

```sh
python3 scripts/process_authorized_book_text.py process \
  --source-id ibn_hisham_sirah \
  --input /secure/local/path/ibn_hisham_pages.jsonl \
  --expected-pages /secure/local/path/ibn_hisham_expected_pages.json \
  --output-dir data/processed/extracted_text/ibn_hisham_sirah
```

Validate page files and their hashes/provenance:

```sh
python3 scripts/process_authorized_book_text.py validate \
  --source-id ibn_hisham_sirah \
  --output-dir data/processed/extracted_text/ibn_hisham_sirah
```

Generate a searchable PDF from the local output. Supply a properly licensed
Arabic TrueType/OpenType font such as Noto Naskh Arabic; no font is bundled:

```sh
python3 scripts/process_authorized_book_text.py pdf \
  --source-id ibn_hisham_sirah \
  --output-dir data/processed/extracted_text/ibn_hisham_sirah \
  --font /path/to/NotoNaskhArabic-Regular.ttf
```

Check every catalog entry and generate PDFs for rights-cleared books that have
local extracted outputs:

```sh
python3 scripts/process_authorized_book_text.py pdf-all \
  --output-root data/processed/extracted_text \
  --font /path/to/NotoNaskhArabic-Regular.ttf
```

The command reports each source as `blocked`, `not_processed`, `generated`, or
`error`. Its overall status is `complete` only when every catalog source has a
generated PDF; otherwise it is `partial_or_blocked`. A blocked source is not
read or modified.

The commands accept `--catalog` to use a separately maintained, validated
catalog path. There is no option to bypass the rights gate. The source must use
an evidence-backed `copyright_status` (`public_domain_verified`,
`license_verified`, or `permission_granted`) and
`verification_status: rights_verified`.

## Outputs and provenance

Generated files live under the requested output directory, normally beneath
ignored `data/processed/`:

- `pages/volume_<volume>_page_<source-index>.json`: raw/normalized text,
  SHA-256, extraction status, source URL, book metadata, and validated
  document-schema metadata.
- `checkpoint.json`: page keys and content hashes written so an identical
  rerun resumes idempotently.
- `book.txt`: normalized UTF-8 text with a provenance header per page.
- `chunks.jsonl`: records produced by the existing deterministic chunker and
  validated against `data/schemas/chunk.schema.json`.
- `manifest.json`: expected/discovered counts, volume ranges, missing and
  duplicate pages, failures, rights state, checksums, and PDF status.
- `book.pdf`: optional searchable/selectable text PDF with an embedded
  caller-supplied font and Arabic shaping.

The chunk's regular `page_start`/`page_end` fields contain only a known numeric
printed-page value. When that is unavailable, they stay `unknown`; the actual
source page index, volume, printed label, and page URL remain in chunk
provenance and the page manifest. This avoids citing URL indexes as printed
pages.

Re-running unchanged input reuses existing page files. If a page's contents
change, the tool refuses to overwrite the previous page unless `--overwrite`
is explicitly supplied. Back up authorized inputs and outputs securely.
Do not commit page exports, extracted full-book text, generated PDFs, or
derived book contents to Git.

## PDF validation

The PDF generator uses fpdf2 with HarfBuzz shaping and embeds the supplied
font. The automated test creates a temporary Arabic PDF, checks that the
embedded-font file is present, extracts text with pypdf to verify Arabic word
search and reading order, and checks that long content creates multiple PDF
pages. Review a generated file in a PDF reader as part of any real-source
workflow; rendering, font coverage, and copy/paste should be checked for that
specific font and document.

## Limitations

- Full-book Turath retrieval, page crawling, and automated pagination are
  disabled; no network retries or rate-control loop is implemented for
  crawling.
- This tool does not download page images, perform OCR, or infer missing page
  labels, chapter headings, volume numbers, or expected page counts.
- `complete` means the export matches its user-supplied expected-page list and
  has no detected duplicates or failures. It does not prove that the list is
  authoritative or that the source text is historically accurate.
- Chunk creation is metadata preparation only. It does not create embeddings,
  write to Qdrant, or claim retrieval quality.
- The test suite uses synthetic local data and mocked HTTP; it does not
  reproduce or validate any of the eight books.
