"""Deterministic, boundary-aware chunking with source location metadata."""

from __future__ import annotations

from dataclasses import asdict, dataclass
import hashlib
import json
import re
from typing import Any


@dataclass(frozen=True)
class TextSegment:
    text: str
    page_number: int | None = None
    chapter_or_section: str = "unknown"


@dataclass(frozen=True)
class ChunkRecord:
    chunk_id: str
    source_id: str
    document_id: str
    title: str
    author: str
    edition: str
    volume: int | str
    page_start: int | str
    page_end: int | str
    chapter_or_section: str
    text: str
    chunk_index: int
    reliability_status: str
    source_type: str
    language: str
    text_provenance: dict[str, str]
    verification_notes: str
    book_title: str
    original_arabic_text: str

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


@dataclass(frozen=True)
class _Unit:
    text: str
    page_number: int | None
    chapter_or_section: str
    paragraph: int
    separator_before: str


_SENTENCE_END = re.compile(r"(?<=[.!?؟؛۔])\s+")


def _split_long_sentence(sentence: str, max_chars: int) -> list[tuple[str, str]]:
    words = sentence.split()
    if not words:
        return []
    tokens: list[tuple[str, str]] = []
    for word in words:
        fragments = (
            [word[index : index + max_chars] for index in range(0, len(word), max_chars)]
            if len(word) > max_chars
            else [word]
        )
        for index, fragment in enumerate(fragments):
            separator = " " if tokens and index == 0 else ""
            tokens.append((fragment, separator))

    pieces: list[tuple[str, str]] = []
    current = ""
    current_separator = ""
    for token, separator in tokens:
        candidate = current + separator + token
        if current and len(candidate) > max_chars:
            pieces.append((current, current_separator))
            current = token
            current_separator = separator
        else:
            if not current:
                current_separator = separator
            current = candidate
    if current:
        pieces.append((current, current_separator))
    return pieces


def _units(segments: list[TextSegment], max_chars: int) -> list[_Unit]:
    units: list[_Unit] = []
    paragraph_index = 0
    for segment in segments:
        for paragraph in re.split(r"\n\s*\n", segment.text.strip()):
            paragraph = paragraph.strip()
            if not paragraph:
                continue
            sentences = [item.strip() for item in _SENTENCE_END.split(paragraph) if item.strip()]
            if not sentences:
                sentences = [paragraph]
            for sentence_index, sentence in enumerate(sentences):
                sentence_separator = " " if sentence_index else ""
                for piece, piece_separator in _split_long_sentence(sentence, max_chars):
                    units.append(
                        _Unit(
                            piece,
                            segment.page_number,
                            segment.chapter_or_section or "unknown",
                            paragraph_index,
                            sentence_separator + piece_separator,
                        )
                    )
                    sentence_separator = ""
            paragraph_index += 1
    return units


def _join_units(units: list[_Unit]) -> str:
    if not units:
        return ""
    parts = [units[0].text]
    for previous, unit in zip(units, units[1:]):
        separator = (
            "\n\n" if previous.paragraph != unit.paragraph else unit.separator_before
        )
        parts.append(separator + unit.text)
    return "".join(parts)


def _location(values: list[int | None]) -> tuple[int | str, int | str]:
    if not values or any(value is None for value in values):
        return "unknown", "unknown"
    known = [value for value in values if value is not None]
    return min(known), max(known)


def chunk_segments(
    segments: list[TextSegment],
    *,
    source_id: str,
    document_id: str,
    title: str,
    author: str,
    edition: str,
    volume: int | str,
    language: str,
    source_type: str,
    text_provenance: dict[str, str],
    verification_notes: str,
    max_chars: int = 1800,
    overlap_chars: int = 200,
) -> list[ChunkRecord]:
    """Split ordered text at sentence/paragraph/chapter boundaries deterministically."""
    if max_chars < 1:
        raise ValueError("max_chars must be a positive integer")
    if overlap_chars < 0 or overlap_chars >= max_chars:
        raise ValueError("overlap_chars must be non-negative and smaller than max_chars")

    units = _units(segments, max_chars)
    if not units:
        raise ValueError("cannot chunk an empty document")

    raw_chunks: list[list[_Unit]] = []
    current: list[_Unit] = []
    for unit in units:
        chapter_changed = bool(
            current and unit.chapter_or_section != current[-1].chapter_or_section
        )
        candidate = current + [unit]
        if current and (
            chapter_changed
            or len(_join_units(candidate)) > max_chars
        ):
            raw_chunks.append(current)
            overlap: list[_Unit] = []
            if not chapter_changed:
                for old_unit in reversed(current):
                    proposed = [old_unit, *overlap]
                    if len(_join_units(proposed)) > overlap_chars:
                        break
                    overlap = proposed
            current = overlap
            if current and len(_join_units([*current, unit])) > max_chars:
                current = []
        current.append(unit)
    if current:
        raw_chunks.append(current)

    records: list[ChunkRecord] = []
    for chunk_units in raw_chunks:
        text = _join_units(chunk_units).strip()
        page_start, page_end = _location([unit.page_number for unit in chunk_units])
        chapter = chunk_units[0].chapter_or_section
        if not text:
            continue
        payload = {
            "source_id": source_id,
            "document_id": document_id,
            "page_start": page_start,
            "page_end": page_end,
            "chapter_or_section": chapter,
            "chunk_index": len(records),
            "text": text,
        }
        chunk_id = hashlib.sha256(
            json.dumps(payload, ensure_ascii=False, sort_keys=True).encode("utf-8")
        ).hexdigest()
        records.append(
            ChunkRecord(
                chunk_id=chunk_id,
                source_id=source_id,
                document_id=document_id,
                title=title,
                author=author,
                edition=edition,
                volume=volume,
                page_start=page_start,
                page_end=page_end,
                chapter_or_section=chapter,
                text=text,
                chunk_index=len(records),
                reliability_status="not_assessed",
                source_type=source_type,
                language=language,
                text_provenance={
                    **text_provenance,
                    "document_location": (
                        f"pages {page_start}-{page_end}"
                        if page_start != "unknown"
                        else "page location unavailable"
                    ),
                },
                verification_notes=verification_notes,
                book_title=title,
                original_arabic_text=text,
            )
        )
    return records
