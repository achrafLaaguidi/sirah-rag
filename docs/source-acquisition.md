# Source acquisition and handling

## Status and scope

The Phase 1 catalog is a research index, not an acquired or verified corpus.
No books or source text are included. A listed work is not cleared for
acquisition, processing, redistribution, or public release until its particular
edition and applicable rights have been checked.

## Find legally accessible sources

1. Prefer publisher, national-library, university-library, or other established
   catalog records for identifying an edition. Check the actual license or
   rights statement from the rights holder or hosting institution.
2. Verify whether the underlying historical work is public domain in the
   applicable jurisdiction. Separately assess the modern edition's editorial
   work, translation, introduction, annotations, scans, and digital copy.
3. Treat freely viewable or downloadable files as access, not as evidence of
   permission to reuse, process, or redistribute.
4. Do not scrape websites or bypass access controls. The optional
   `scripts/acquire_sources.py` tool only uses a cataloged direct HTTP(S) URL
   after the exact source's rights are cleared and its acquisition status is
   explicitly set to `available`. It does not add cookies, credentials, or
   access-control workarounds.
5. If rights, terms, or provenance remain unclear, do not acquire or ingest
   the file; leave the record marked `not_verified`.

### Turath page access and text exports

The public Turath homepage and one cataloged book page were reviewed on
2026-12-23 using ordinary unauthenticated HTTPS requests. The page returned
server-rendered HTML with a main reader, an `article.paper` content element,
printed-page label, and previous/next navigation. No terms-of-use or rights
statement was found on the inspected page or homepage; the tested `/terms` and
`/privacy` paths returned 404. Page visibility and navigation do not grant
permission to automate full-book retrieval or reproduce a modern edition
locally. Accordingly, the repository does not implement full-book Turath
extraction or pagination.

The `inspect-turath` command requests exactly one cataloged page to report its
structure and navigation metadata. It does not return, store, or process the
page's book text. Full-book extraction remains disabled unless the applicable
terms and edition-specific rights are independently verified and a future
change is explicitly authorized.

For content supplied through an authorized local route, use the page-aligned
JSONL workflow in [book-text-processing.md](./book-text-processing.md). The
catalog entry must first contain evidence-backed
`copyright_status` (`public_domain_verified`, `license_verified`, or
`permission_granted`) and `verification_status: rights_verified`. The workflow
checks those fields before reading the local export. It does not change catalog
rights statuses or contact Turath for full-text content.

## Record edition and acquisition metadata

For every candidate, verify and record title as printed, author/compiler,
editor/translator, edition statement, publisher, publication place and year,
volume count, language, stable catalog identifier, and any errata or relevant
edition notes. Do not infer publication data from the original author's era or
from an unrelated edition.

The source catalog's `source_url` is a bibliographic or authorized-source
reference, not proof of permission. `access_date` records an actual catalog or
source review date; use `unknown` until one is recorded. Do not use a search
result or a catalog aggregator as rights clearance. `copyright_status` and
`verification_status` must say what is known, not what is hoped to be true.
The optional `acquisition` object records discovery and direct-file URLs,
availability, file format, local path, download date, checksum, edition-match
status, and notes. A direct-file URL or an `available` status alone is not
rights clearance.

The acquisition command writes books and its report only under ignored
`data/raw/` paths. It validates HTTP(S), response status and content type,
PDF/TXT signatures, UTF-8 text, optional SHA-256, and file size; it writes
atomically, refuses overwrites, reuses identical files, retries transient
failures, and resumes only when the server confirms the requested byte range.
HTTP 403 and other access denials are reported; the downloader does not retry
them or attempt to bypass them. Only PDF and UTF-8 TXT are supported.

The ingestion gate requires an explicitly cleared rights status in both the
source catalog and the document record, and `rights_verified` in the source
catalog. It checks these fields before opening, hashing, or extracting the
document and before generating or persisting derived data. A historical
author's death date, religious subject matter, or a freely accessible Turath
or library URL does not satisfy this gate.

`synthetic_test_fixture` is reserved for generated test material; it is not a
rights determination for any real book or edition. The ingestion library
rejects it by default. Tests may opt in explicitly when exercising generated
fixtures, but the production ingestion CLI has no option to enable this
status. Actual sources must use a supported, evidence-backed status such as
`public_domain_verified`, `license_verified`, or `permission_granted`.

## Scans, extraction, and OCR

- Keep lawfully obtained scans outside Git, in an access-controlled local
  location or (when later configured) Google Drive.
- Record the scan's edition, source URL or catalog identifier, acquisition
  date, file checksum, and rights decision in the private source manifest.
- OCR output is a derivative, not a substitute for the scan or its page
  references. Preserve page-level alignment and record OCR tool/version,
  language settings, and human correction status.
- The Phase 2 extractor supports PDFs with selectable text and UTF-8 TXT files.
  It rejects scanned/image-only PDFs; OCR is not implemented.
- Extracted text is stored separately from source files and retains PDF page
  numbers. Preserve the unmodified extraction output for audit and apply only
  conservative Unicode/whitespace normalization to the processed copy.
- Any future OCR implementation must define a review process for Arabic text,
  diacritics, names, dates, and right-to-left layout before use.

## Provenance and storage

Git may contain the catalog, schemas, code, documentation, and small synthetic
test fixtures. Do not put PDFs, EPUBs, scans, OCR text, full book transcriptions,
large datasets, embeddings, or restricted derivatives in GitHub. Keep source
files and generated corpus artifacts outside tracked repository content; use
Google Drive for large Colab workflows with access controls and backups. Retain
source IDs and edition/location references in every derived record.

## Conflicting reports and narration assessment

Cataloging a work records its existence and bibliographic identity; it does not
grade its contents. Do not infer that every report in a Seerah or history book
is authentic. Preserve the wording and attribution of individual sources,
record disagreements, cite exact volume/page or hadith identifiers where
available, and distinguish a source's own assessment from later scholarly
evaluation. Unresolved attribution, rights, or grading questions must remain
visible and be escalated for human review.

## Current candidate review

The initial catalog includes eight classical candidates. Turath book pages were
reviewed on 2026-12-22 and their listed edition, publisher, publication-date,
and volume details were recorded where supplied. On 2026-12-23, a direct PDF
link for volume 1 was found on each page and recorded in the source catalog.
Read-only HEAD requests to all eight direct-file URLs returned HTTP 403 from
this environment. No file was fetched, no 403 was bypassed, and edition match
therefore remains `unknown`. Internet Archive searches found candidate
catalog records but did not establish rights for a specific matching edition.

All eight acquisition records are `requires_manual_access`; none is
`downloaded`. All source entries remain `partially_verified` with
`copyright_status: not_verified`. The pages provide no rights clearance for
reuse of their modern editions or hosted scans. Before processing, match each
candidate to an authoritative bibliographic record and independently establish
permissions for the exact edition and intended use. No real documents,
extracted pages, chunks, or vector records have been created.
