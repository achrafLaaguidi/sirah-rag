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
4. Do not scrape websites, bypass access controls, or automatically download
   books. Obtain content manually through a lawful route and only after the
   intended use is permitted.
5. If rights, terms, or provenance remain unclear, do not acquire or ingest
   the file; leave the record marked `not_verified`.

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
and volume details were recorded where supplied. Those entries remain
`partially_verified` pending comparison with publisher or established library
records. The pages provide no rights clearance for reuse of the listed modern
editions or hosted scans, so all `copyright_status` values remain
`not_verified`. The subject matter does not change this rights analysis. No
source has been downloaded or approved for ingestion. Before processing, match
each candidate to an authoritative bibliographic record and independently
establish permissions for the exact edition and intended use.
