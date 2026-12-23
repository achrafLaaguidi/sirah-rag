"""Rights-gated processing for locally supplied, page-aligned book text."""

from __future__ import annotations

from collections import Counter, defaultdict
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
import hashlib
from html.parser import HTMLParser
import json
import os
from pathlib import Path
import re
import tempfile
from typing import Any
from urllib.parse import parse_qs, urlencode, urljoin, urlparse, urlunparse

import httpx
import jsonschema

from backend.app.services.semantic_chunking import TextSegment, chunk_segments
from backend.app.services.source_rights import (
    SourceRightsError,
    load_source_catalog,
    require_source_rights,
)
from backend.app.services.text_cleaning import clean_text


_UNKNOWN = {"unknown", "not_verified"}
_SAFE_ID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]*$")
_MAX_INSPECTION_BYTES = 2 * 1024 * 1024


class BookTextError(ValueError):
    """Raised when local book text cannot be processed safely or traceably."""


@dataclass(frozen=True)
class BookTextPage:
    source_id: str
    volume: int | str
    source_page_index: int
    printed_page_number: int | str
    page_url: str
    chapter_or_section: str
    raw_text: str
    normalized_text: str
    content_hash: str
    extracted_at: str
    extraction_status: str
    failure_reason: str | None = None


def _is_unknown(value: object) -> bool:
    return value is None or (isinstance(value, str) and value in _UNKNOWN)


def _require_source(
    source_id: str,
    catalog_path: Path,
) -> dict[str, Any]:
    if not isinstance(source_id, str) or not _SAFE_ID.fullmatch(source_id):
        raise BookTextError("source_id contains unsupported characters")
    try:
        catalog = load_source_catalog(catalog_path)
    except SourceRightsError as exc:
        raise BookTextError(str(exc)) from exc
    source = catalog.get(source_id)
    if source is None:
        raise BookTextError(f"source_id {source_id!r} is not in the source catalog")
    try:
        require_source_rights(source)
    except SourceRightsError as exc:
        raise BookTextError(
            f"source {source_id!r} is not cleared for text processing: {exc}"
        ) from exc
    return source


def _valid_http_url(value: object, field: str) -> str:
    if not isinstance(value, str):
        raise BookTextError(f"{field} must be an absolute HTTP or HTTPS URL")
    try:
        parsed = urlparse(value)
    except ValueError as exc:
        raise BookTextError(f"{field} is malformed") from exc
    if (
        parsed.scheme not in {"http", "https"}
        or not parsed.netloc
        or parsed.username is not None
        or parsed.password is not None
    ):
        raise BookTextError(f"{field} must be an absolute HTTP or HTTPS URL")
    return value


def _parse_volume(value: object, line_number: int) -> int | str:
    if _is_unknown(value):
        return "unknown"
    if isinstance(value, bool) or not isinstance(value, int) or value < 1:
        raise BookTextError(f"line {line_number}: volume must be a positive integer or unknown")
    return value


def _parse_printed_page(value: object, line_number: int) -> int | str:
    if _is_unknown(value):
        return "unknown"
    if isinstance(value, bool) or not isinstance(value, (int, str)):
        raise BookTextError(
            f"line {line_number}: printed_page_number must be an integer, string, or unknown"
        )
    if isinstance(value, int) and value < 1:
        raise BookTextError(f"line {line_number}: printed page number must be positive")
    if isinstance(value, str) and not value.strip():
        raise BookTextError(f"line {line_number}: printed page number cannot be empty")
    return value


def _parse_page(record: object, line_number: int, source_id: str) -> BookTextPage:
    if not isinstance(record, dict):
        raise BookTextError(f"line {line_number}: page record must be a JSON object")
    if record.get("source_id") != source_id:
        raise BookTextError(
            f"line {line_number}: source_id does not match requested source {source_id!r}"
        )
    source_page_index = record.get("source_page_index")
    if (
        isinstance(source_page_index, bool)
        or not isinstance(source_page_index, int)
        or source_page_index < 0
    ):
        raise BookTextError(
            f"line {line_number}: source_page_index must be a non-negative integer"
        )

    volume = _parse_volume(record.get("volume", "unknown"), line_number)
    printed_page = _parse_printed_page(record.get("printed_page_number"), line_number)
    page_url = _valid_http_url(record.get("page_url"), f"line {line_number} page_url")
    section = record.get("chapter_or_section", "unknown")
    if not isinstance(section, str) or not section.strip():
        raise BookTextError(
            f"line {line_number}: chapter_or_section must be non-empty text or 'unknown'"
        )
    status = record.get("extraction_status", "extracted")
    if not isinstance(status, str) or status not in {"extracted", "failed"}:
        raise BookTextError(
            f"line {line_number}: extraction_status must be 'extracted' or 'failed'"
        )
    raw_text = record.get("raw_text", "")
    failure_reason = record.get("failure_reason")
    if not isinstance(raw_text, str):
        raise BookTextError(f"line {line_number}: raw_text must be a string")
    if status == "extracted" and not raw_text.strip():
        raise BookTextError(f"line {line_number}: extracted page has empty raw_text")
    if status == "failed" and (not isinstance(failure_reason, str) or not failure_reason.strip()):
        raise BookTextError(
            f"line {line_number}: failed page must include a failure_reason"
        )
    normalized = clean_text(raw_text)
    if status == "extracted" and not normalized:
        raise BookTextError(f"line {line_number}: page is empty after conservative cleaning")
    digest = hashlib.sha256(raw_text.encode("utf-8")).hexdigest() if raw_text else ""
    return BookTextPage(
        source_id=source_id,
        volume=volume,
        source_page_index=source_page_index,
        printed_page_number=printed_page,
        page_url=page_url,
        chapter_or_section=section.strip() or "unknown",
        raw_text=raw_text,
        normalized_text=normalized,
        content_hash=digest,
        extracted_at=datetime.now(timezone.utc).isoformat(),
        extraction_status=status,
        failure_reason=failure_reason.strip() if isinstance(failure_reason, str) else None,
    )


def read_page_export(path: Path, source_id: str) -> list[BookTextPage]:
    """Read strict UTF-8 JSONL records without guessing page locations."""
    export_path = Path(path)
    if not export_path.is_file():
        raise BookTextError(f"page export does not exist or is not a file: {export_path}")
    pages: list[BookTextPage] = []
    try:
        with export_path.open(encoding="utf-8") as handle:
            for line_number, line in enumerate(handle, start=1):
                if not line.strip():
                    continue
                try:
                    record = json.loads(line)
                except json.JSONDecodeError as exc:
                    raise BookTextError(
                        f"line {line_number}: invalid JSON: {exc.msg}"
                    ) from exc
                pages.append(_parse_page(record, line_number, source_id))
    except (OSError, UnicodeDecodeError) as exc:
        raise BookTextError(f"cannot read UTF-8 page export {export_path}: {exc}") from exc
    if not pages:
        raise BookTextError(f"page export contains no page records: {export_path}")
    return _order_pages(pages)


def _order_pages(pages: list[BookTextPage]) -> list[BookTextPage]:
    volume_order: list[int | str] = []
    groups: dict[int | str, list[BookTextPage]] = defaultdict(list)
    for page in pages:
        if page.volume not in groups:
            volume_order.append(page.volume)
        groups[page.volume].append(page)
    if all(isinstance(volume, int) for volume in volume_order):
        volume_order.sort()
    ordered: list[BookTextPage] = []
    for volume in volume_order:
        ordered.extend(sorted(groups[volume], key=lambda page: page.source_page_index))
    return ordered


def _read_expected_pages(path: Path | None, source_id: str) -> dict[int | str, list[int]] | None:
    if path is None:
        return None
    expected_path = Path(path)
    try:
        data = json.loads(expected_path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise BookTextError(f"cannot read expected-page manifest {expected_path}: {exc}") from exc
    if not isinstance(data, dict) or data.get("source_id") != source_id:
        raise BookTextError("expected-page manifest must name the requested source_id")
    volumes = data.get("volumes")
    if not isinstance(volumes, list) or not volumes:
        raise BookTextError("expected-page manifest must contain a non-empty volumes list")
    expected: dict[int | str, list[int]] = {}
    for position, item in enumerate(volumes, start=1):
        if not isinstance(item, dict):
            raise BookTextError(f"expected-page volume entry {position} must be an object")
        volume = _parse_volume(item.get("volume", "unknown"), position)
        indexes = item.get("page_indexes")
        if not isinstance(indexes, list) or not indexes:
            raise BookTextError(
                f"expected-page volume entry {position} needs non-empty page_indexes"
            )
        if any(
            isinstance(index, bool) or not isinstance(index, int) or index < 0
            for index in indexes
        ):
            raise BookTextError(
                f"expected-page volume entry {position} has invalid page indexes"
            )
        if len(set(indexes)) != len(indexes):
            raise BookTextError(
                f"expected-page volume entry {position} contains duplicate indexes"
            )
        if volume in expected:
            raise BookTextError(f"expected-page manifest repeats volume {volume!r}")
        expected[volume] = sorted(indexes)
    return expected


def _coverage_report(
    pages: list[BookTextPage],
    expected: dict[int | str, list[int]] | None,
) -> dict[str, Any]:
    seen_by_volume: dict[int | str, list[int]] = defaultdict(list)
    urls: Counter[str] = Counter()
    hashes: Counter[str] = Counter()
    for page in pages:
        seen_by_volume[page.volume].append(page.source_page_index)
        urls[page.page_url] += 1
        if page.content_hash:
            hashes[page.content_hash] += 1

    duplicate_indexes = [
        {"volume": volume, "source_page_index": index}
        for volume, indexes in seen_by_volume.items()
        for index, count in Counter(indexes).items()
        if count > 1
    ]
    duplicate_urls = sorted(url for url, count in urls.items() if count > 1)
    duplicate_content_hashes = sorted(digest for digest, count in hashes.items() if count > 1)
    missing: list[dict[str, int | str]] = []
    unexpected: list[dict[str, int | str]] = []
    if expected is not None:
        for volume, expected_indexes in expected.items():
            actual = set(seen_by_volume.get(volume, []))
            missing.extend(
                {"volume": volume, "source_page_index": index}
                for index in sorted(set(expected_indexes) - actual)
            )
        for volume, indexes in seen_by_volume.items():
            allowed = set(expected.get(volume, []))
            unexpected.extend(
                {"volume": volume, "source_page_index": index}
                for index in sorted(set(indexes) - allowed)
            )
    else:
        for volume, indexes in seen_by_volume.items():
            if indexes:
                missing.extend(
                    {"volume": volume, "source_page_index": index}
                    for index in range(min(indexes), max(indexes) + 1)
                    if index not in set(indexes)
                )
    failed_pages = [
        {
            "volume": page.volume,
            "source_page_index": page.source_page_index,
            "reason": page.failure_reason,
        }
        for page in pages
        if page.extraction_status == "failed"
    ]
    expected_count = sum(len(indexes) for indexes in expected.values()) if expected else None
    all_expected_present = (
        expected is not None
        and not missing
        and not unexpected
        and not duplicate_indexes
        and not duplicate_urls
        and not duplicate_content_hashes
        and not failed_pages
    )
    return {
        "expected_page_count": expected_count,
        "coverage_verifiable": expected is not None,
        "missing_pages": missing,
        "unexpected_pages": unexpected,
        "duplicate_page_indexes": duplicate_indexes,
        "duplicate_page_urls": duplicate_urls,
        "duplicate_page_content_hashes": duplicate_content_hashes,
        "failed_pages": failed_pages,
        "completion_status": "complete" if all_expected_present else "incomplete_or_unverified",
    }


def _validate_record(record: dict[str, Any], schema_path: Path, kind: str) -> None:
    try:
        schema = json.loads(schema_path.read_text(encoding="utf-8"))
        validator = jsonschema.Draft202012Validator(
            schema,
            format_checker=jsonschema.FormatChecker(),
        )
        errors = sorted(validator.iter_errors(record), key=lambda error: list(error.path))
    except (OSError, json.JSONDecodeError, jsonschema.SchemaError) as exc:
        raise BookTextError(f"cannot validate {kind} metadata: {exc}") from exc
    if errors:
        details = "; ".join(error.message for error in errors)
        raise BookTextError(f"generated {kind} metadata is invalid: {details}")


def document_metadata_for_page(
    page: BookTextPage,
    source: dict[str, Any],
) -> dict[str, Any]:
    printed = page.printed_page_number
    page_location = printed if isinstance(printed, int) else "unknown"
    return {
        "document_id": (
            f"{page.source_id}-v{page.volume}-page-{page.source_page_index}"
        ),
        "source_id": page.source_id,
        "document_type": "extracted_text",
        "title": source["title_ar"],
        "language": source["language"],
        "edition": source["edition"],
        "volume": page.volume,
        "page_start": page_location,
        "page_end": page_location,
        "chapter_or_section": page.chapter_or_section,
        "source_url": page.page_url,
        "acquired_at": "unknown",
        "copyright_status": source["copyright_status"],
        "text_provenance": {
            "origin": page.page_url,
            "method": "authorized local page-text export; NFC and whitespace normalization",
            "recorded_at": page.extracted_at[:10],
        },
        "verification_notes": (
            "Source rights verified in the catalog. Source page index is distinct "
            "from the printed page number; no missing locator is inferred."
        ),
    }


def page_to_chunk_records(
    page: BookTextPage,
    source: dict[str, Any],
    *,
    document_id: str | None = None,
    max_chunk_chars: int = 1800,
    overlap_chars: int = 200,
) -> list[dict[str, Any]]:
    if page.extraction_status != "extracted":
        return []
    source_page_number = (
        page.printed_page_number
        if isinstance(page.printed_page_number, int)
        else None
    )
    document_id = document_id or (
        f"{page.source_id}-v{page.volume}-page-{page.source_page_index}"
    )
    chunks = chunk_segments(
        [
            TextSegment(
                text=page.normalized_text,
                page_number=source_page_number,
                chapter_or_section=page.chapter_or_section,
            )
        ],
        source_id=page.source_id,
        document_id=document_id,
        title=source["title_ar"],
        author=source["author"],
        edition=source["edition"],
        volume=page.volume,
        language=source["language"],
        source_type=source["source_type"],
        text_provenance={
            "origin": page.page_url,
            "method": "authorized local page-text export; deterministic chunking",
        },
        verification_notes=(
            "The source record is rights-verified; this processing does not "
            "assess the authenticity of transmitted reports."
        ),
        max_chars=max_chunk_chars,
        overlap_chars=overlap_chars,
    )
    result: list[dict[str, Any]] = []
    for chunk in chunks:
        item = chunk.to_dict()
        item["text_provenance"]["document_location"] = (
            f"volume {page.volume}; source page index {page.source_page_index}; "
            f"printed page {page.printed_page_number}"
        )
        result.append(item)
    return result


def _atomic_write(path: Path, content: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary: Path | None = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="w",
            encoding="utf-8",
            dir=path.parent,
            prefix=f".{path.name}.",
            suffix=".tmp",
            delete=False,
        ) as handle:
            temporary = Path(handle.name)
            handle.write(content)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temporary, path)
    finally:
        if temporary is not None and temporary.exists():
            temporary.unlink()


def _volume_token(volume: int | str) -> str:
    return f"{volume:03d}" if isinstance(volume, int) else "unknown"


def _page_file_path(directory: Path, filename: object) -> Path:
    if not isinstance(filename, str) or Path(filename).name != filename or not filename.endswith(
        ".json"
    ):
        raise BookTextError("manifest contains an unsafe page filename")
    page_root = (directory / "pages").resolve()
    path = directory / "pages" / filename
    if not path.resolve().is_relative_to(page_root):
        raise BookTextError("manifest page path escapes the pages directory")
    return path


def _ensure_output_source(directory: Path, source_id: str) -> None:
    manifest_path = directory / "manifest.json"
    if not manifest_path.exists():
        return
    try:
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise BookTextError(f"existing output manifest is invalid: {exc}") from exc
    if not isinstance(manifest, dict) or manifest.get("source_id") != source_id:
        raise BookTextError(
            f"output directory belongs to another source: {manifest_path}"
        )


def _write_page_records(
    pages: list[BookTextPage],
    source: dict[str, Any],
    output_dir: Path,
    *,
    overwrite: bool,
) -> list[dict[str, Any]]:
    pages_dir = output_dir / "pages"
    duplicate_counts: Counter[tuple[int | str, int]] = Counter()
    records: list[dict[str, Any]] = []
    for page in pages:
        key = (page.volume, page.source_page_index)
        duplicate_counts[key] += 1
        duplicate_suffix = (
            f"_duplicate_{duplicate_counts[key]:02d}" if duplicate_counts[key] > 1 else ""
        )
        filename = (
            f"volume_{_volume_token(page.volume)}_page_"
            f"{page.source_page_index:06d}{duplicate_suffix}.json"
        )
        path = pages_dir / filename
        document_metadata = document_metadata_for_page(page, source)
        schema_root = Path(__file__).resolve().parents[3] / "data/schemas"
        _validate_record(
            document_metadata,
            schema_root / "document.schema.json",
            "document",
        )
        record = {
            **asdict(page),
            "book_title": source["title_ar"],
            "author": source["author"],
            "edition": source["edition"],
            "document_metadata": document_metadata,
            "page_file": filename,
        }
        rendered = json.dumps(record, ensure_ascii=False, indent=2) + "\n"
        if path.exists():
            try:
                previous = json.loads(path.read_text(encoding="utf-8"))
            except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
                raise BookTextError(f"existing page file is invalid: {path}: {exc}") from exc
            if previous.get("source_id") != page.source_id:
                raise BookTextError(f"existing page file belongs to another source: {path}")
            if previous.get("content_hash") != page.content_hash:
                if not overwrite:
                    raise BookTextError(
                        f"refusing to overwrite changed page output {path}; "
                        "choose a new output directory or pass --overwrite"
                    )
                _atomic_write(path, rendered)
        else:
            _atomic_write(path, rendered)
        records.append(record)
        checkpoint = {
            "source_id": page.source_id,
            "completed_page_keys": [
                f"{item['volume']}:{item['source_page_index']}:{item['content_hash']}"
                for item in records
            ],
            "updated_at": datetime.now(timezone.utc).isoformat(),
        }
        _atomic_write(
            output_dir / "checkpoint.json",
            json.dumps(checkpoint, ensure_ascii=False, indent=2) + "\n",
        )
    return records


def process_authorized_page_export(
    *,
    source_id: str,
    input_path: Path,
    output_dir: Path,
    catalog_path: Path = Path("data/sources/source_catalog.yaml"),
    expected_pages_path: Path | None = None,
    dry_run: bool = False,
    overwrite: bool = False,
    max_chunk_chars: int = 1800,
    overlap_chars: int = 200,
) -> dict[str, Any]:
    """Process a local page export only after source rights pass the catalog gate."""
    if max_chunk_chars < 1:
        raise BookTextError("max_chunk_chars must be a positive integer")
    if overlap_chars < 0 or overlap_chars >= max_chunk_chars:
        raise BookTextError("overlap_chars must be non-negative and smaller than max_chunk_chars")
    source = _require_source(source_id, catalog_path)
    pages = read_page_export(input_path, source_id)
    expected = _read_expected_pages(expected_pages_path, source_id)
    coverage = _coverage_report(pages, expected)
    summary = {
        "source_id": source_id,
        "book_title": source["title_ar"],
        "discovered_page_count": len(pages),
        "first_page_index": {
            "volume": pages[0].volume,
            "source_page_index": pages[0].source_page_index,
        },
        "last_page_index": {
            "volume": pages[-1].volume,
            "source_page_index": pages[-1].source_page_index,
        },
        "volume_ranges": [
            {
                "volume": volume,
                "first_source_page_index": min(
                    page.source_page_index for page in pages if page.volume == volume
                ),
                "last_source_page_index": max(
                    page.source_page_index for page in pages if page.volume == volume
                ),
            }
            for volume in dict.fromkeys(page.volume for page in pages)
        ],
        "rights_status": source["copyright_status"],
        **coverage,
    }
    if dry_run:
        return summary

    destination = Path(output_dir)
    _ensure_output_source(destination, source_id)
    page_records = _write_page_records(pages, source, destination, overwrite=overwrite)
    schema_root = Path(__file__).resolve().parents[3] / "data/schemas"
    chunk_records: list[dict[str, Any]] = []
    for page, page_record in zip(pages, page_records, strict=True):
        chunk_records.extend(
            page_to_chunk_records(
                page,
                source,
                document_id=Path(page_record["page_file"]).stem,
                max_chunk_chars=max_chunk_chars,
                overlap_chars=overlap_chars,
            )
        )
    chunk_validator = jsonschema.Draft202012Validator(
        json.loads((schema_root / "chunk.schema.json").read_text(encoding="utf-8")),
        format_checker=jsonschema.FormatChecker(),
    )
    chunk_errors = [
        error.message
        for record in chunk_records
        for error in chunk_validator.iter_errors(record)
    ]
    if chunk_errors:
        raise BookTextError("generated chunk metadata is invalid: " + "; ".join(chunk_errors))
    _atomic_write(
        destination / "chunks.jsonl",
        "".join(json.dumps(item, ensure_ascii=False, sort_keys=True) + "\n" for item in chunk_records),
    )
    text_parts = []
    for page in pages:
        if page.extraction_status != "extracted":
            continue
        text_parts.append(
            f"[volume={page.volume}; source_page_index={page.source_page_index}; "
            f"printed_page_number={page.printed_page_number}; page_url={page.page_url}]\n"
            f"{page.normalized_text}"
        )
    book_text_path = destination / "book.txt"
    text_content = "\n\n".join(text_parts) + "\n"
    if book_text_path.exists() and not overwrite:
        try:
            existing_text = book_text_path.read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError) as exc:
            raise BookTextError(f"cannot read existing book text {book_text_path}: {exc}") from exc
        if existing_text != text_content:
            raise BookTextError(
                f"refusing to overwrite changed book text {book_text_path}; "
                "choose a new output directory or pass --overwrite"
            )
    else:
        _atomic_write(book_text_path, text_content)

    manifest = {
        **summary,
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "extracted_page_count": sum(page.extraction_status == "extracted" for page in pages),
        "failed_page_count": sum(page.extraction_status == "failed" for page in pages),
        "source_metadata": source,
        "expected_pages_source": "user_supplied" if expected is not None else "not_provided",
        "pages": [
            {
                "volume": item["volume"],
                "source_page_index": item["source_page_index"],
                "printed_page_number": item["printed_page_number"],
                "page_url": item["page_url"],
                "page_file": item["page_file"],
                "content_hash": item["content_hash"],
                "extraction_status": item["extraction_status"],
            }
            for item in page_records
        ],
        "chunk_count": len(chunk_records),
        "chunk_file": "chunks.jsonl",
        "text_file": "book.txt",
        "pdf_generation_status": "not_generated",
        "terms_rights_verification_status": source["verification_status"],
        "completion_note": (
            "Coverage is only marked complete when a user-supplied expected-page "
            "list is fully represented with no failures or duplicates. The list "
            "itself is not independently verified by this tool."
        ),
    }
    _atomic_write(
        destination / "manifest.json",
        json.dumps(manifest, ensure_ascii=False, indent=2) + "\n",
    )
    return manifest


def validate_processed_book(
    *,
    source_id: str,
    output_dir: Path,
    catalog_path: Path = Path("data/sources/source_catalog.yaml"),
) -> dict[str, Any]:
    source = _require_source(source_id, catalog_path)
    directory = Path(output_dir)
    try:
        manifest = json.loads((directory / "manifest.json").read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise BookTextError(f"cannot read book manifest in {directory}: {exc}") from exc
    if not isinstance(manifest, dict):
        raise BookTextError("book manifest must be a JSON object")
    if manifest.get("source_id") != source_id:
        raise BookTextError("book manifest source_id does not match requested source")
    if manifest.get("source_metadata") != source:
        raise BookTextError(
            "source catalog metadata changed since extraction; reprocess the export"
        )
    page_items = manifest.get("pages")
    if not isinstance(page_items, list):
        raise BookTextError("book manifest pages must be a list")
    if manifest.get("completion_status") not in {
        "complete",
        "incomplete_or_unverified",
    }:
        raise BookTextError("book manifest has an invalid completion status")
    checked_pages = 0
    for item in page_items:
        if not isinstance(item, dict):
            raise BookTextError("book manifest contains an invalid page entry")
        page_path = _page_file_path(directory, item.get("page_file"))
        try:
            page = json.loads(page_path.read_text(encoding="utf-8"))
        except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise BookTextError(f"cannot read extracted page {page_path}: {exc}") from exc
        if not isinstance(page, dict):
            raise BookTextError(f"extracted page is not a JSON object: {page_path}")
        if (
            page.get("source_id") != source_id
            or page.get("content_hash") != item.get("content_hash")
        ):
            raise BookTextError(f"page provenance or content hash mismatch: {page_path}")
        parsed_page = _parse_page(page, checked_pages + 1, source_id)
        if parsed_page.content_hash != item.get("content_hash"):
            raise BookTextError(f"page content hash mismatch: {page_path}")
        if page.get("normalized_text") != parsed_page.normalized_text:
            raise BookTextError(f"normalized text mismatch: {page_path}")
        if page.get("page_file") != item.get("page_file"):
            raise BookTextError(f"page file reference mismatch: {page_path}")
        document_metadata = page.get("document_metadata")
        if not isinstance(document_metadata, dict):
            raise BookTextError(f"page document metadata is missing: {page_path}")
        _validate_record(
            document_metadata,
            Path(__file__).resolve().parents[3] / "data/schemas/document.schema.json",
            "document",
        )
        if (
            document_metadata.get("source_id") != source_id
            or document_metadata.get("source_url") != page.get("page_url")
            or document_metadata.get("copyright_status") != source["copyright_status"]
            or document_metadata.get("volume") != page.get("volume")
        ):
            raise BookTextError(f"page document metadata mismatch: {page_path}")
        checked_pages += 1
    return {
        "source_id": source_id,
        "validated_page_count": checked_pages,
        "completion_status": manifest["completion_status"],
        "rights_status": source["copyright_status"],
    }


def generate_searchable_pdf(
    *,
    source_id: str,
    output_dir: Path,
    font_path: Path,
    catalog_path: Path = Path("data/sources/source_catalog.yaml"),
    overwrite: bool = False,
) -> Path:
    source = _require_source(source_id, catalog_path)
    validate_processed_book(
        source_id=source_id,
        output_dir=output_dir,
        catalog_path=catalog_path,
    )
    directory = Path(output_dir)
    try:
        manifest = json.loads((directory / "manifest.json").read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise BookTextError(f"cannot read book manifest in {directory}: {exc}") from exc
    if not isinstance(manifest, dict) or manifest.get("source_id") != source_id:
        raise BookTextError("book manifest source_id does not match requested source")
    font_file = Path(font_path)
    if not font_file.is_file():
        raise BookTextError(
            "an installed, licensed Arabic TrueType/OpenType font file is required"
        )
    output_path = directory / "book.pdf"
    if output_path.exists() and not overwrite:
        raise BookTextError(
            f"refusing to overwrite existing PDF {output_path}; pass --overwrite"
        )
    try:
        from fpdf import FPDF
        from fpdf.errors import FPDFException
    except ImportError as exc:
        raise BookTextError("PDF generation requires fpdf2; install project dependencies") from exc

    pages: list[dict[str, Any]] = []
    for item in manifest.get("pages", []):
        if item.get("extraction_status") != "extracted":
            continue
        page_path = _page_file_path(directory, item.get("page_file"))
        try:
            page = json.loads(page_path.read_text(encoding="utf-8"))
        except (OSError, UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise BookTextError(f"cannot read extracted page {page_path}: {exc}") from exc
        if not isinstance(page, dict) or page.get("source_id") != source_id:
            raise BookTextError(f"page belongs to a different source: {page_path}")
        pages.append(page)
    if not pages:
        raise BookTextError("there are no successfully extracted pages to render")

    class SearchableBookPDF(FPDF):
        current_reference = ""

        def footer(self) -> None:
            self.set_y(-14)
            self.set_font("ArabicBook", size=8)
            self.set_text_shaping(
                use_shaping_engine=True,
                direction="rtl",
                script="arab",
                language="ara",
            )
            self.cell(
                0,
                7,
                text=(
                    f"المصدر: {source['title_ar']} | {self.current_reference} | "
                    f"صفحة الملف {self.page_no()}"
                ),
                align="R",
            )

    temporary_pdf: Path | None = None
    try:
        pdf = SearchableBookPDF()
        pdf.set_margins(18, 18, 18)
        pdf.set_auto_page_break(auto=True, margin=20)
        pdf.add_font("ArabicBook", fname=str(font_file))
        pdf.set_text_shaping(
            use_shaping_engine=True,
            direction="rtl",
            script="arab",
            language="ara",
        )
        pdf.set_title(source["title_ar"])
        pdf.set_author(source["author"])
        pdf.set_subject(
            f"{source_id}; edition={source['edition']}; "
            f"coverage={manifest['completion_status']}"
        )
        coverage_label = (
            "مكتمل وفق قائمة الصفحات المقدمة"
            if manifest["completion_status"] == "complete"
            else "جزئي أو غير مكتمل التحقق"
        )
        pdf.add_page()

        def write_line(text: str, height: int) -> None:
            pdf.multi_cell(
                0,
                height,
                text=text,
                align="R",
                new_x="LMARGIN",
                new_y="NEXT",
            )

        pdf.set_font("ArabicBook", size=17)
        write_line(source["title_ar"], 10)
        pdf.set_font("ArabicBook", size=10)
        write_line(
            (
                f"{source['author']} | {source['edition']} | {coverage_label}"
            ),
            7,
        )
        pdf.ln(5)
        for page in pages:
            volume = page["volume"]
            page_index = page["source_page_index"]
            printed = page["printed_page_number"]
            pdf.current_reference = (
                f"المجلد {volume}؛ فهرس الصفحة المصدرية {page_index}؛ "
                f"رقم الصفحة المطبوعة {printed}"
            )
            pdf.set_font("ArabicBook", size=11)
            write_line(pdf.current_reference, 7)
            heading = page["chapter_or_section"]
            if heading not in _UNKNOWN:
                pdf.set_font("ArabicBook", size=14)
                write_line(heading, 9)
            pdf.set_font("ArabicBook", size=12)
            for paragraph in page["normalized_text"].split("\n\n"):
                if paragraph:
                    write_line(paragraph, 8)
                    pdf.ln(1)
        with tempfile.NamedTemporaryFile(
            dir=directory,
            prefix=".book.",
            suffix=".pdf",
            delete=False,
        ) as handle:
            temporary_pdf = Path(handle.name)
        pdf.output(str(temporary_pdf))
        os.replace(temporary_pdf, output_path)
    except (FPDFException, OSError, RuntimeError, ValueError, UnicodeError) as exc:
        raise BookTextError(f"cannot generate searchable Arabic PDF: {exc}") from exc
    finally:
        if temporary_pdf is not None and temporary_pdf.exists():
            temporary_pdf.unlink()
    if output_path.stat().st_size == 0:
        raise BookTextError("PDF generation produced an empty file")
    manifest["pdf_generation_status"] = "generated"
    manifest["pdf_file"] = output_path.name
    manifest["pdf_sha256"] = hashlib.sha256(output_path.read_bytes()).hexdigest()
    _atomic_write(
        directory / "manifest.json",
        json.dumps(manifest, ensure_ascii=False, indent=2) + "\n",
    )
    return output_path


def generate_pdfs_for_authorized_books(
    *,
    output_root: Path,
    font_path: Path,
    catalog_path: Path = Path("data/sources/source_catalog.yaml"),
    overwrite: bool = False,
) -> dict[str, Any]:
    """Generate PDFs for cleared sources with processed local page exports."""
    try:
        catalog = load_source_catalog(catalog_path)
    except SourceRightsError as exc:
        raise BookTextError(str(exc)) from exc
    results: list[dict[str, str]] = []
    for source_id, source in catalog.items():
        try:
            require_source_rights(source)
        except SourceRightsError as exc:
            results.append({"source_id": source_id, "status": "blocked", "reason": str(exc)})
            continue
        book_dir = Path(output_root) / source_id
        if not (book_dir / "manifest.json").is_file():
            results.append(
                {
                    "source_id": source_id,
                    "status": "not_processed",
                    "reason": "no local extraction manifest exists",
                }
            )
            continue
        try:
            output_path = generate_searchable_pdf(
                source_id=source_id,
                output_dir=book_dir,
                font_path=font_path,
                catalog_path=catalog_path,
                overwrite=overwrite,
            )
        except BookTextError as exc:
            results.append({"source_id": source_id, "status": "error", "reason": str(exc)})
        else:
            results.append(
                {"source_id": source_id, "status": "generated", "pdf_file": str(output_path)}
            )
    all_generated = bool(results) and all(
        result["status"] == "generated" for result in results
    )
    return {
        "status": "complete" if all_generated else "partial_or_blocked",
        "results": results,
    }


class _TurathPageInspector(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.stack: list[tuple[str, str | None]] = []
        self.elements: set[str] = set()
        self.links: dict[str, str] = {}
        self.title = ""
        self._title_depth = 0
        self._page_label_depth = 0
        self._page_label_parts: list[str] = []
        self.content_path_verified = False

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        values = dict(attrs)
        classes = set((values.get("class") or "").split())
        ancestors = [
            (ancestor_tag, frozenset(ancestor_classes))
            for ancestor_tag, ancestor_class in self.stack
            for ancestor_classes in [set((ancestor_class or "").split())]
        ]
        self.stack.append((tag, values.get("class")))
        if tag == "title":
            self._title_depth += 1
        if tag == "link" and values.get("rel") in {"prev", "next", "canonical"}:
            self.links[values["rel"]] = values.get("href", "")
        if tag == "article" and "paper" in classes:
            self.elements.add("article.paper")
            self.content_path_verified = (
                any(tag == "main" for tag, _ in ancestors)
                and any(tag == "div" and "reader" in classes for tag, classes in ancestors)
                and any(
                    tag == "div" and "reader-body" in classes
                    for tag, classes in ancestors
                )
                and any(
                    tag == "div" and "reader-main" in classes
                    for tag, classes in ancestors
                )
            )
        if tag == "main":
            self.elements.add("main")
        if tag == "div" and "reader" in classes:
            self.elements.add("div.reader")
        if tag == "div" and "reader-body" in classes:
            self.elements.add("div.reader-body")
        if tag == "nav" and "pager" in classes:
            self.elements.add("nav.pager")
        if tag == "div" and "reader-main" in classes:
            self.elements.add("div.reader-main")
        if tag == "div" and "page-no" in classes:
            self.elements.add("div.page-no")
            self._page_label_depth += 1

    def handle_endtag(self, tag: str) -> None:
        for index in range(len(self.stack) - 1, -1, -1):
            if self.stack[index][0] == tag:
                removed = self.stack[index:]
                del self.stack[index:]
                self._title_depth -= sum(
                    item_tag == "title" for item_tag, _ in removed
                )
                self._page_label_depth -= sum(
                    item_tag == "div"
                    and "page-no" in set((item_class or "").split())
                    for item_tag, item_class in removed
                )
                break

    def handle_data(self, data: str) -> None:
        if self._title_depth:
            self.title += data
        if self._page_label_depth:
            self._page_label_parts.append(data)


def inspect_turath_page(
    *,
    source_id: str,
    page_index: int,
    catalog_path: Path = Path("data/sources/source_catalog.yaml"),
    timeout_seconds: float = 15,
) -> dict[str, Any]:
    """Inspect one ordinary Turath HTML page; never extract or save its book text."""
    if (
        isinstance(page_index, bool)
        or not isinstance(page_index, int)
        or page_index < 0
    ):
        raise BookTextError("page index must be a non-negative integer")
    if timeout_seconds <= 0:
        raise BookTextError("timeout must be positive")
    try:
        catalog = load_source_catalog(catalog_path)
    except SourceRightsError as exc:
        raise BookTextError(str(exc)) from exc
    source = catalog.get(source_id)
    if source is None:
        raise BookTextError(f"source_id {source_id!r} is not in the source catalog")
    source_url = _valid_http_url(source["source_url"], "catalog source_url")
    parsed = urlparse(source_url)
    if parsed.hostname != "turath.io" or not parsed.path.startswith("/book/"):
        raise BookTextError("single-page inspection is limited to cataloged Turath book URLs")
    query = parse_qs(parsed.query)
    query["page"] = [str(page_index)]
    page_url = urlunparse(parsed._replace(query=urlencode(query, doseq=True)))
    try:
        with httpx.Client(
            timeout=httpx.Timeout(timeout_seconds),
            follow_redirects=False,
            headers={"Accept": "text/html"},
        ) as client:
            with client.stream("GET", page_url) as response:
                if 300 <= response.status_code < 400:
                    raise BookTextError(
                        f"Turath inspection received redirect status {response.status_code}; "
                        "redirects are not followed"
                    )
                response.raise_for_status()
                content_type = response.headers.get("content-type", "").lower()
                if "text/html" not in content_type:
                    raise BookTextError(
                        f"Turath inspection expected HTML, received {content_type or 'unknown'}"
                    )
                chunks: list[bytes] = []
                size = 0
                for chunk in response.iter_bytes():
                    size += len(chunk)
                    if size > _MAX_INSPECTION_BYTES:
                        raise BookTextError("Turath inspection page exceeds the 2 MiB limit")
                    chunks.append(chunk)
                content = b"".join(chunks).decode("utf-8", errors="strict")
    except BookTextError:
        raise
    except (httpx.HTTPError, UnicodeDecodeError) as exc:
        raise BookTextError(f"Turath page inspection failed: {exc}") from exc

    parser = _TurathPageInspector()
    parser.feed(content)
    parser.close()
    selector_path = [
        "main",
        "div.reader",
        "div.reader-body",
        "div.reader-main",
        "article.paper",
    ]
    structure_verified = (
        "main" in parser.elements
        and "div.reader" in parser.elements
        and "div.reader-body" in parser.elements
        and "div.reader-main" in parser.elements
        and "article.paper" in parser.elements
        and "div.page-no" in parser.elements
        and "nav.pager" in parser.elements
        and parser.content_path_verified
    )
    if not parser.title or not structure_verified:
        raise BookTextError(
            "Turath page has an unexpected or incomplete HTML structure; no content was extracted"
        )
    page_label = " ".join("".join(parser._page_label_parts).split())
    return {
        "source_id": source_id,
        "requested_page_index": page_index,
        "page_url": page_url,
        "page_title": parser.title.strip(),
        "printed_page_label": page_label or "unknown",
        "main_content_selector": "article.paper",
        "verified_selector_path": selector_path,
        "navigation": {
            key: urljoin(page_url, value) for key, value in parser.links.items()
        },
        "terms_rights_status": source["copyright_status"],
        "full_book_extraction_enabled": False,
        "notice": (
            "This command inspects one ordinary HTML page only. It does not "
            "extract, store, or paginate book text; full-book retrieval remains "
            "disabled until source terms and edition-specific permissions are verified."
        ),
    }


def full_book_turath_extraction_status() -> str:
    """Return the fixed safe status; no full-book Turath extractor is implemented."""
    return "disabled_terms_and_edition_rights_not_verified"
