# Sources and citation policy

## Source classification

The catalog uses these source planning categories:

- **Classical Seerah:** works primarily focused on the Prophet's life and
  biography.
- **Hadith collections:** collections containing reports relevant to Seerah;
  cite individual reports and identifiers rather than treating a collection
  label as a historical conclusion.
- **Classical Islamic history:** historical and biographical compilations that
  include Seerah material.
- **Scholarly studies:** modern academic research and reference works.
- **Modern research and educational references:** contemporary research or
  educational material, assessed for authorship, methodology, and rights.

The initial catalog contains eight classical candidates in the first three
categories. The latter categories are defined for future source review and do
not yet contain approved candidates.

## Bibliographic metadata and verification

Each source record includes a stable `source_id`, Arabic and original title
fields, author, optional Hijri death year, source type, language, edition,
publisher, publication year, volume count, reliability notes, copyright status,
reference URL, access date, and verification status. Unknown facts are explicitly
marked `unknown`; unverified claims must not be presented as confirmed.

Prefer primary publisher or established library catalog records for editions.
Record which fact each catalog lookup supports and distinguish it from
independent verification. The current Turath records support selected
bibliographic fields such as edition, publisher, publication date, and volume
count. These records are marked `partially_verified` because the details have
not yet been independently confirmed against publishers or library catalogs.
Turath listings are discovery and bibliographic references; they do not
establish reuse rights, licensing, or narration authenticity.

## Trusted source selection

- Prefer identifiable primary sources and reputable scholarly editions,
  translations, or reference works with clear publication metadata.
- Record author/compiler, title, editor or translator, publisher, edition,
  publication year, language, stable identifier or URL, and acquisition date
  when available.
- Record why a source is considered suitable and note material limitations,
  editorial choices, or known disagreements.
- Do not treat inclusion in the corpus as proof that every narration is
  authentic or that scholarly disagreement is settled.

## Provenance and traceability

- Every ingested document and derived text must retain a stable source ID.
- Preserve page, chapter, section, volume, or other available location
  information through extraction, chunking, indexing, and answer generation.
- Store transformation and tool/version metadata sufficient to reproduce
  derived artifacts.
- Citations shown to users must point to the source and a useful location;
  generated answers must not cite a source that was not retrieved as evidence.
- Clearly distinguish direct quotation, translation, paraphrase, and model
  explanation.

## Copyright and permitted use

- Check copyright, license, jurisdiction, and terms of service before acquiring
  or processing a source.
- Do not commit copyrighted books, scans, or substantial copied text without
  explicit permission or a clearly applicable license.
- Public availability does not by itself grant permission to redistribute or
  process a work.
- Ingestion requires a cleared `copyright_status` on both the source and its
  document metadata, plus `verification_status: rights_verified` on the source.
  The gate runs before source-document reads, extraction, writes, embedding, or
  vector-store initialization.
- `synthetic_test_fixture` is a test-only marker for generated content, not a
  public-domain, license, or permission status. It is rejected by default;
  only explicitly opted-in tests may use it. The production ingestion CLI
  cannot enable this test-only path.
- Keep restricted source files and derived artifacts out of public Git history.
- Prefer openly licensed or public-domain materials whose status has been
  verified; retain evidence of the applicable terms.
- Where a source cannot be redistributed, document its metadata and permitted
  workflow without publishing its contents.
- Treat the underlying historical work and the modern edition, translation,
  commentary, scan, and digital copy as separate rights questions.
- A work's religious subject, public importance, or connection to the Prophet
  does not itself grant copyright permission. A historical text may be public
  domain while a modern edited edition, annotations, typesetting, scan, or
  hosted digital copy has separate rights. Do not mark rights verified without
  a license, rights-holder statement, or jurisdiction-specific public-domain
  assessment that covers the intended use.
- Store source files outside Git in an access-controlled location; any future
  Drive workflow must define access controls and backups.
- Full-text page exports and searchable PDFs are derivatives. Generate them
  only for a rights-cleared exact edition and permitted purpose. Keep original
  extracted text, normalized text, page URL, volume, source-page index, and
  printed page label distinct and traceable. An unknown printed page label
  must remain unknown.
- Public Turath HTML access is not permission for automated full-book
  retrieval or local reproduction. The repository's Turath inspector is
  single-page and metadata-only; its full-book connector stays disabled until
  terms and edition-specific permissions are independently verified.
- See `docs/source-acquisition.md` for acquisition, scan/OCR, and provenance
  procedures. Phase 1 performed no downloads or extraction. Phase 2 supports
  selectable-text PDF and UTF-8 TXT extraction only; OCR is not implemented.

## Disputed or uncertain narrations

- Preserve a source's own grading or attribution where available and attribute
  it to that source or named scholarly authority.
- Do not silently normalize conflicting accounts into a single certain claim.
- When sources disagree or grading is uncertain, make that uncertainty visible
  and cite the relevant positions accurately.
- Do not make independent claims of authenticity unless the evidence and
  attribution support them.

## Review and corrections

- Review source metadata and citation rendering before publishing corpus-backed
  responses.
- Corrected or superseded source records should retain an audit trail.
- Escalate unclear rights, provenance, attribution, or scholarly questions for
  human review rather than silently making assumptions.
- Before future ingestion, verify an exact edition, permissions for the
  intended use, source origin, and stable page/section locators. Carry those
  facts into document and chunk metadata and validate records against the
  schemas under `data/schemas/`.
- All current catalog entries remain `not_verified` for copyright and are
  unapproved for ingestion. No catalog entry may be marked cleared solely to
  make a test pass; tests use separately generated synthetic source records.
