# Chunking strategy

Chunking is implemented by `backend/app/services/semantic_chunking.py`. It
processes ordered text segments and prefers supplied chapter/section changes,
paragraph boundaries, and sentence boundaries. A long sentence is safely
split at whitespace, then at Unicode character boundaries only for oversized
tokens. Text order and punctuation are retained.

`max_chars` and `overlap_chars` are configurable. Defaults are 1800 and 200
characters; overlap must be smaller than the maximum chunk size. Overlap
repeats a bounded tail to support continuity. Repeated passages in the source
are preserved rather than text-deduplicated; deterministic chunk IDs include
the sequential index so repeated passages remain distinct while reruns remain
idempotent. Chunk IDs are hashes of source/document identity, location, index,
and text.

Each chunk includes source and document IDs, title and author, volume and page
range when known, edition, chapter/section, language, text, index, source
category, provenance, and verification notes. `reliability_status` starts at
`not_assessed`; the pipeline does not evaluate narration authenticity.
`book_title` and `original_arabic_text` are retained as compatibility fields
from the Phase 1 chunk schema. `original_arabic_text` mirrors the text for
non-Arabic records too; new consumers should use `text`.

The pipeline respects chapter metadata and segment boundaries. It does not
reliably infer headings from arbitrary PDFs or remove repeated headers and
footers. No OCR, paraphrasing, diacritic removal, or content rewriting occurs.
