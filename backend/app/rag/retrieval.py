"""Query embedding, filtered Qdrant retrieval, and traceable evidence ranking."""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
import math
from pathlib import Path
import re
import unicodedata
from typing import Any, Mapping, Protocol

import yaml

from backend.app.rag.vector_store import SearchResult, VectorStore
from backend.app.services.embedding_service import EmbeddingService, validate_embeddings
from scripts.validate_source_catalog import validate_catalog


MAX_QUERY_CHARS = 4096
MAX_TOP_K = 100
MAX_CANDIDATES = 400
_FILTER_KEYS = {
    "document_id",
    "source_type",
    "chapter_or_section",
    "volume",
    "language",
    "reliability_status",
}
_PROVENANCE_FIELDS = (
    "chunk_id",
    "source_id",
    "document_id",
    "title",
    "author",
    "chapter_or_section",
    "volume",
    "page_start",
    "page_end",
    "text",
    "reliability_status",
    "source_type",
)


class RetrievalError(ValueError):
    """Raised when a query or retrieval configuration is invalid."""


class QueryEmbeddingService(Protocol):
    def embed(self, texts: list[str]) -> list[list[float]]: ...


class RetrievalStore(Protocol):
    def initialize(self, dimensions: int) -> None: ...

    def search(
        self,
        vector: list[float],
        *,
        limit: int = 10,
        source_ids: list[str] | None = None,
        filters: dict[str, str | int | list[str | int]] | None = None,
        score_threshold: float | None = None,
    ) -> list[SearchResult]: ...


@dataclass(frozen=True)
class RetrievalFilters:
    source_ids: tuple[str, ...] = ()
    document_ids: tuple[str, ...] = ()
    source_types: tuple[str, ...] = ()
    chapter: str | None = None
    volume: int | str | None = None
    language: str | None = None
    reliability_status: str | None = None
    metadata: Mapping[str, str | int | tuple[str | int, ...]] = field(
        default_factory=dict
    )

    def to_qdrant(self) -> tuple[list[str] | None, dict[str, str | int | list[str | int]]]:
        _validate_string_values("source_ids", self.source_ids)
        _validate_string_values("document_ids", self.document_ids)
        _validate_string_values("source_types", self.source_types)
        conditions: dict[str, str | int | list[str | int]] = {}
        if self.document_ids:
            conditions["document_id"] = list(self.document_ids)
        if self.source_types:
            conditions["source_type"] = list(self.source_types)
        if self.chapter is not None:
            _validate_string_value("chapter", self.chapter)
            conditions["chapter_or_section"] = self.chapter
        if self.volume is not None:
            if not isinstance(self.volume, (int, str)) or isinstance(self.volume, bool):
                raise RetrievalError("volume filter must be an integer or explicit string")
            if isinstance(self.volume, str) and not self.volume.strip():
                raise RetrievalError("volume filter cannot be empty")
            conditions["volume"] = self.volume
        if self.language is not None:
            _validate_string_value("language", self.language)
            conditions["language"] = self.language
        if self.reliability_status is not None:
            _validate_string_value("reliability_status", self.reliability_status)
            conditions["reliability_status"] = self.reliability_status
        for key, value in self.metadata.items():
            if key not in _FILTER_KEYS:
                raise RetrievalError(f"unsupported metadata filter: {key!r}")
            if isinstance(value, tuple):
                _validate_string_values(key, value)
                conditions[key] = list(value)
            elif isinstance(value, str):
                _validate_string_value(key, value)
                conditions[key] = value
            elif isinstance(value, int) and not isinstance(value, bool):
                conditions[key] = value
            else:
                raise RetrievalError(f"invalid value for metadata filter {key!r}")
        return (list(self.source_ids) or None), conditions


@dataclass(frozen=True)
class Evidence:
    chunk_id: str
    source_id: str
    document_id: str
    title: str
    author: str
    chapter: str
    volume: int | str
    page_start: int | str
    page_end: int | str
    text: str
    score: float
    reliability_status: str
    source_type: str
    source_metadata: dict[str, Any]
    provenance_complete: bool
    missing_provenance: tuple[str, ...]
    rank: int = 0

    def to_dict(self) -> dict[str, Any]:
        result = asdict(self)
        result["missing_provenance"] = list(self.missing_provenance)
        return result


@dataclass(frozen=True)
class RetrievalResponse:
    original_query: str
    normalized_query: str
    configuration: dict[str, Any]
    evidence: tuple[Evidence, ...]
    diagnostics: dict[str, Any]
    warnings: tuple[str, ...]

    def to_dict(self) -> dict[str, Any]:
        return {
            "original_query": self.original_query,
            "normalized_query": self.normalized_query,
            "configuration": self.configuration,
            "evidence": [item.to_dict() for item in self.evidence],
            "diagnostics": self.diagnostics,
            "warnings": list(self.warnings),
        }


def _validate_string_value(field_name: str, value: str) -> None:
    if not isinstance(value, str) or not value.strip():
        raise RetrievalError(f"{field_name} filter values must be non-empty strings")


def _validate_string_values(field_name: str, values: tuple[str, ...]) -> None:
    if not isinstance(values, tuple) or any(
        not isinstance(value, str) or not value.strip() for value in values
    ):
        raise RetrievalError(f"{field_name} must contain only non-empty strings")


def normalize_query(query: str, *, max_chars: int = MAX_QUERY_CHARS) -> str:
    if not isinstance(query, str):
        raise RetrievalError("query must be a string")
    if len(query) > max_chars:
        raise RetrievalError(f"query exceeds the {max_chars}-character limit")
    if any(unicodedata.category(char) == "Cc" and char not in "\t\n\r" for char in query):
        raise RetrievalError("query contains unsupported control characters")
    normalized = unicodedata.normalize("NFC", query)
    normalized = re.sub(r"\s+", " ", normalized).strip()
    if not normalized:
        raise RetrievalError("query must not be empty")
    return normalized


def _load_catalog(path: Path | None) -> dict[str, dict[str, Any]]:
    if path is None:
        return {}
    errors = validate_catalog(path)
    if errors:
        raise RetrievalError("invalid source catalog: " + "; ".join(errors))
    try:
        catalog = yaml.safe_load(path.read_text(encoding="utf-8"))
    except (OSError, yaml.YAMLError) as exc:
        raise RetrievalError(f"cannot load source catalog {path}: {exc}") from exc
    return {entry["source_id"]: entry for entry in catalog["sources"]}


class RetrievalService:
    """Run retrieval independently from generation and expose source evidence."""

    def __init__(
        self,
        *,
        embedding_service: QueryEmbeddingService,
        vector_store: RetrievalStore,
        source_catalog_path: Path | None = Path("data/sources/source_catalog.yaml"),
        source_catalog: Mapping[str, Mapping[str, Any]] | None = None,
        max_query_chars: int = MAX_QUERY_CHARS,
        max_top_k: int = MAX_TOP_K,
        max_candidates: int = MAX_CANDIDATES,
        candidate_multiplier: int = 4,
        diversity_score_tolerance: float = 0.05,
        duplicate_similarity_threshold: float = 0.92,
    ) -> None:
        if max_query_chars < 1:
            raise ValueError("max_query_chars must be positive")
        if not 1 <= max_top_k <= MAX_TOP_K:
            raise ValueError(f"max_top_k must be between 1 and {MAX_TOP_K}")
        if max_candidates < max_top_k:
            raise ValueError("max_candidates must be at least max_top_k")
        if candidate_multiplier < 1:
            raise ValueError("candidate_multiplier must be positive")
        if not 0 <= diversity_score_tolerance <= 1:
            raise ValueError("diversity_score_tolerance must be between 0 and 1")
        if not 0 < duplicate_similarity_threshold <= 1:
            raise ValueError("duplicate_similarity_threshold must be in (0, 1]")
        self.embedding_service = embedding_service
        self.vector_store = vector_store
        self.max_query_chars = max_query_chars
        self.max_top_k = max_top_k
        self.max_candidates = max_candidates
        self.candidate_multiplier = candidate_multiplier
        self.diversity_score_tolerance = diversity_score_tolerance
        self.duplicate_similarity_threshold = duplicate_similarity_threshold
        self.source_catalog = (
            {key: dict(value) for key, value in source_catalog.items()}
            if source_catalog is not None
            else _load_catalog(source_catalog_path)
        )

    def retrieve(
        self,
        query: str,
        top_k: int = 5,
        filters: RetrievalFilters | Mapping[str, Any] | None = None,
        score_threshold: float | None = None,
    ) -> RetrievalResponse:
        return self.retrieve_many(
            [query],
            top_k=top_k,
            filters=filters,
            score_threshold=score_threshold,
        )[0]

    def retrieve_many(
        self,
        queries: list[str],
        *,
        top_k: int = 5,
        filters: RetrievalFilters | Mapping[str, Any] | None = None,
        score_threshold: float | None = None,
    ) -> list[RetrievalResponse]:
        if not queries:
            raise RetrievalError("at least one query is required")
        if not isinstance(top_k, int) or isinstance(top_k, bool) or not 1 <= top_k <= self.max_top_k:
            raise RetrievalError(f"top_k must be an integer between 1 and {self.max_top_k}")
        if score_threshold is not None and (
            not isinstance(score_threshold, (int, float))
            or isinstance(score_threshold, bool)
            or not math.isfinite(float(score_threshold))
            or not -1 <= float(score_threshold) <= 1
        ):
            raise RetrievalError("score_threshold must be a finite cosine score in [-1, 1]")

        normalized_queries = [
            normalize_query(query, max_chars=self.max_query_chars) for query in queries
        ]
        parsed_filters = self._coerce_filters(filters)
        source_ids, qdrant_filters = parsed_filters.to_qdrant()
        vectors = self.embedding_service.embed(normalized_queries)
        dimensions = validate_embeddings(vectors, expected_count=len(queries))
        try:
            self.vector_store.initialize(dimensions)
        except ValueError as exc:
            # A server configuration fault, not an invalid question.
            raise RetrievalError(str(exc)) from exc
        candidate_limit = min(
            self.max_candidates,
            max(top_k, top_k * self.candidate_multiplier),
        )
        responses: list[RetrievalResponse] = []
        expected_model = getattr(self.embedding_service, "model_name", None)
        store_model = getattr(self.vector_store, "embedding_model", None)
        if expected_model and store_model and expected_model != store_model:
            raise RetrievalError(
                "configured query/vector-store embedding model mismatch: "
                f"{expected_model!r} != {store_model!r}"
            )
        for original, normalized, vector in zip(queries, normalized_queries, vectors):
            results = self.vector_store.search(
                vector,
                limit=candidate_limit,
                source_ids=source_ids,
                filters=qdrant_filters,
                score_threshold=float(score_threshold) if score_threshold is not None else None,
            )
            accepted = [
                result
                for result in results
                if score_threshold is None or result.score >= float(score_threshold)
            ]
            unique, duplicate_ids = self._unique_chunk_ids(accepted)
            evidence = [self._evidence(result) for result in unique]
            ranked, overlap_count, diversity_count = self._rank_and_diversify(
                evidence, top_k
            )
            warnings: list[str] = []
            if any(not item.provenance_complete for item in ranked):
                warnings.append("one or more results have incomplete citation provenance")
            mismatches = [
                item.chunk_id
                for item, result in zip(evidence, unique)
                if expected_model
                and result.payload.get("_embedding_model")
                and result.payload["_embedding_model"] != expected_model
            ]
            if mismatches:
                raise RetrievalError(
                    "query/document embedding model mismatch for chunk IDs: "
                    + ", ".join(mismatches)
                )
            dimension_mismatches = [
                result.chunk_id
                for result in unique
                if result.payload.get("_embedding_dimensions") is not None
                and result.payload["_embedding_dimensions"] != dimensions
            ]
            if dimension_mismatches:
                raise RetrievalError(
                    "query/document embedding dimension mismatch for chunk IDs: "
                    + ", ".join(dimension_mismatches)
                )
            unknown_model = [
                result.chunk_id
                for result in unique
                if expected_model and not result.payload.get("_embedding_model")
            ]
            if unknown_model:
                warnings.append(
                    "stored embedding model is not recorded for one or more points; "
                    "query/document model compatibility cannot be verified"
                )
            if not ranked:
                warnings.append("no evidence met the retrieval filters and score threshold")
            responses.append(
                RetrievalResponse(
                    original_query=original,
                    normalized_query=normalized,
                    configuration={
                        "top_k": top_k,
                        "candidate_limit": candidate_limit,
                        "score_threshold": score_threshold,
                        "embedding_model": expected_model or "not_recorded",
                        "embedding_dimensions": dimensions,
                        "filters": {
                            "source_ids": source_ids or [],
                            **qdrant_filters,
                        },
                        "ranking": {
                            "source_diversity_tolerance": self.diversity_score_tolerance,
                            "overlap_similarity_threshold": self.duplicate_similarity_threshold,
                        },
                    },
                    evidence=tuple(ranked),
                    diagnostics={
                        "queries_embedded": len(queries),
                        "candidate_results": len(results),
                        "above_score_threshold": len(accepted),
                        "duplicate_chunk_ids_removed": duplicate_ids,
                        "overlapping_chunks_suppressed": overlap_count,
                        "source_diversity_selections": diversity_count,
                        "returned_results": len(ranked),
                    },
                    warnings=tuple(warnings),
                )
            )
        return responses

    @staticmethod
    def _coerce_filters(
        filters: RetrievalFilters | Mapping[str, Any] | None,
    ) -> RetrievalFilters:
        if filters is None:
            return RetrievalFilters()
        if isinstance(filters, RetrievalFilters):
            return filters
        if not isinstance(filters, Mapping):
            raise RetrievalError("filters must be RetrievalFilters or a mapping")
        accepted = {
            "source_ids",
            "document_ids",
            "source_types",
            "chapter",
            "volume",
            "language",
            "reliability_status",
            "metadata",
        }
        unknown = set(filters) - accepted
        if unknown:
            raise RetrievalError("unsupported filter fields: " + ", ".join(sorted(unknown)))

        def strings(name: str) -> tuple[str, ...]:
            value = filters.get(name, ())
            if isinstance(value, str) or not isinstance(value, (list, tuple)):
                raise RetrievalError(f"{name} must be a list of strings")
            values = tuple(value)
            _validate_string_values(name, values)
            return values

        metadata = filters.get("metadata", {})
        if not isinstance(metadata, Mapping):
            raise RetrievalError("metadata filters must be a mapping")
        return RetrievalFilters(
            source_ids=strings("source_ids"),
            document_ids=strings("document_ids"),
            source_types=strings("source_types"),
            chapter=filters.get("chapter"),
            volume=filters.get("volume"),
            language=filters.get("language"),
            reliability_status=filters.get("reliability_status"),
            metadata=metadata,
        )

    @staticmethod
    def _unique_chunk_ids(
        results: list[SearchResult],
    ) -> tuple[list[SearchResult], int]:
        best_by_id: dict[str, SearchResult] = {}
        for result in results:
            current = best_by_id.get(result.chunk_id)
            if current is None or result.score > current.score:
                best_by_id[result.chunk_id] = result
        unique = sorted(
            best_by_id.values(),
            key=lambda result: (-result.score, result.chunk_id),
        )
        return unique, len(results) - len(unique)

    def _evidence(self, result: SearchResult) -> Evidence:
        payload = result.payload
        source_id = _string_or_unknown(payload.get("source_id"))
        source = self.source_catalog.get(source_id)
        title = _string_or_unknown(payload.get("title") or payload.get("book_title"))
        chapter = _string_or_unknown(
            payload.get("chapter_or_section") or payload.get("chapter")
        )
        value_map: dict[str, Any] = {
            "chunk_id": payload.get("chunk_id") or result.chunk_id,
            "source_id": payload.get("source_id"),
            "document_id": payload.get("document_id"),
            "title": payload.get("title") or payload.get("book_title"),
            "author": payload.get("author"),
            "chapter_or_section": payload.get("chapter_or_section") or payload.get("chapter"),
            "volume": payload.get("volume"),
            "page_start": payload.get("page_start"),
            "page_end": payload.get("page_end"),
            "text": payload.get("text") or payload.get("original_arabic_text"),
            "reliability_status": payload.get("reliability_status"),
            "source_type": payload.get("source_type"),
        }
        missing: list[str] = []
        for field_name in _PROVENANCE_FIELDS:
            value = value_map[field_name]
            if value is None or value == "" or value == "unknown" or value == "not_verified":
                missing.append(field_name)
        if source is None:
            missing.append("source_metadata")
        page_unknown = (
            value_map["page_start"] in (None, "", "unknown", "not_verified")
            or value_map["page_end"] in (None, "", "unknown", "not_verified")
        )
        if page_unknown and "page_reference" not in missing:
            missing.append("page_reference")
        return Evidence(
            chunk_id=str(value_map["chunk_id"] or "unknown"),
            source_id=source_id,
            document_id=_string_or_unknown(payload.get("document_id")),
            title=title,
            author=_string_or_unknown(payload.get("author")),
            chapter=chapter,
            volume=_scalar_or_unknown(payload.get("volume")),
            page_start=_scalar_or_unknown(payload.get("page_start")),
            page_end=_scalar_or_unknown(payload.get("page_end")),
            text=_string_or_unknown(
                payload.get("text") or payload.get("original_arabic_text")
            ),
            score=float(result.score),
            reliability_status=_string_or_unknown(payload.get("reliability_status")),
            source_type=_string_or_unknown(payload.get("source_type")),
            source_metadata=dict(source) if source is not None else {},
            provenance_complete=not missing,
            missing_provenance=tuple(dict.fromkeys(missing)),
        )

    def _rank_and_diversify(
        self,
        evidence: list[Evidence],
        top_k: int,
    ) -> tuple[list[Evidence], int, int]:
        ordered = sorted(evidence, key=lambda item: (-item.score, item.chunk_id))
        deduplicated: list[Evidence] = []
        overlap_count = 0
        for candidate in ordered:
            if any(
                self._overlapping_duplicate(candidate, selected)
                for selected in deduplicated
            ):
                overlap_count += 1
                continue
            deduplicated.append(candidate)

        selected: list[Evidence] = []
        remaining = list(deduplicated)
        diversity_selections = 0
        while remaining and len(selected) < top_k:
            best_score = remaining[0].score
            selected_sources = {item.source_id for item in selected}
            alternative = next(
                (
                    item
                    for item in remaining[1:]
                    if item.source_id not in selected_sources
                    and best_score - item.score <= self.diversity_score_tolerance
                ),
                None,
            )
            if (
                alternative is not None
                and remaining[0].source_id in selected_sources
            ):
                chosen = alternative
                diversity_selections += 1
            else:
                chosen = remaining[0]
            remaining.remove(chosen)
            selected.append(chosen)

        return [
            Evidence(**{**asdict(item), "rank": index})
            for index, item in enumerate(selected, start=1)
        ], overlap_count, diversity_selections

    def _overlapping_duplicate(self, left: Evidence, right: Evidence) -> bool:
        if (
            left.source_id != right.source_id
            or left.document_id != right.document_id
            or left.chapter != right.chapter
        ):
            return False
        if not _pages_overlap(left, right):
            return False
        left_tokens = _token_set(left.text)
        right_tokens = _token_set(right.text)
        if not left_tokens or not right_tokens:
            return False
        similarity = len(left_tokens & right_tokens) / len(left_tokens | right_tokens)
        return similarity >= self.duplicate_similarity_threshold


def _string_or_unknown(value: Any) -> str:
    return value if isinstance(value, str) and value else "unknown"


def _scalar_or_unknown(value: Any) -> int | str:
    return value if isinstance(value, (int, str)) and not isinstance(value, bool) else "unknown"


def _pages_overlap(left: Evidence, right: Evidence) -> bool:
    if not all(isinstance(value, int) for value in (left.page_start, left.page_end, right.page_start, right.page_end)):
        return True
    return left.page_start <= right.page_end and right.page_start <= left.page_end


def _token_set(text: str) -> set[str]:
    return {token.casefold() for token in re.findall(r"\w+", text, flags=re.UNICODE)}
