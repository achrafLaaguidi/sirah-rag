"""Extract selectable text from permitted PDF and UTF-8 text documents."""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path


class DocumentExtractionError(ValueError):
    """Raised when a document cannot be extracted without losing provenance."""


@dataclass(frozen=True)
class ExtractedPage:
    page_number: int | None
    text: str


@dataclass(frozen=True)
class ExtractedDocument:
    path: Path
    format: str
    pages: tuple[ExtractedPage, ...]


def extract_document(path: Path) -> ExtractedDocument:
    """Extract text while retaining PDF page numbers and UTF-8 text unchanged."""
    path = Path(path)
    if not path.is_file():
        raise DocumentExtractionError(f"document does not exist or is not a file: {path}")

    extension = path.suffix.lower()
    if extension == ".txt":
        try:
            text = path.read_text(encoding="utf-8-sig")
        except (OSError, UnicodeDecodeError) as exc:
            raise DocumentExtractionError(f"cannot read UTF-8 text document {path}: {exc}") from exc
        if not text.strip():
            raise DocumentExtractionError(f"text document contains no text: {path}")
        return ExtractedDocument(path, "txt", (ExtractedPage(None, text),))

    if extension != ".pdf":
        raise DocumentExtractionError(
            f"unsupported document format {extension or '<no extension>'!r}; "
            "supported formats are .pdf and .txt"
        )

    try:
        from pypdf import PdfReader
        from pypdf.errors import PdfReadError
    except ImportError as exc:
        raise DocumentExtractionError(
            "PDF extraction requires pypdf; install the project PDF dependencies"
        ) from exc

    try:
        reader = PdfReader(str(path), strict=True)
        pages = tuple(
            ExtractedPage(index, page.extract_text() or "")
            for index, page in enumerate(reader.pages, start=1)
        )
    except (OSError, PdfReadError) as exc:
        raise DocumentExtractionError(f"cannot extract PDF {path}: {exc}") from exc

    if not pages:
        raise DocumentExtractionError(
            f"PDF contains no selectable text: {path}; OCR is not implemented"
        )
    empty_pages = [page.page_number for page in pages if not page.text.strip()]
    if empty_pages:
        raise DocumentExtractionError(
            f"PDF pages {empty_pages} contain no selectable text: {path}; "
            "refusing to silently omit potentially scanned content; OCR is not implemented"
        )
    return ExtractedDocument(path, "pdf", pages)
