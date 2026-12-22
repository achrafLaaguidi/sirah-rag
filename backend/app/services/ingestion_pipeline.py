"""Reproducible orchestration for extraction, cleaning, chunking, and indexing."""

from __future__ import annotations

from datetime import datetime, timezone
import hashlib
from importlib.metadata import PackageNotFoundError, version
import json
import logging
import os
from pathlib import Path
import re
import sys
import tempfile
from typing import Any

import jsonschema
import yaml

from backend.app.rag.vector_store import VectorStore
from backend.app.services.document_ingestion import extract_document
from backend.app.services.embedding_service import EmbeddingService, validate_embeddings
from backend.app.services.semantic_chunking import TextSegment, chunk_segments
from backend.app.services.text_cleaning import clean_text
from scripts.validate_metadata import validate_metadata
from scripts.validate_source_catalog import validate_catalog


LOGGER = logging.getLogger(__name__)
_CLEARED_RIGHTS = {
    "public_domain_verified",
    "license_verified",
    "permission_granted",
}
_SYNTHETIC_TEST_RIGHTS = "synthetic_test_fixture"
_SAFE_ID = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]*$")


def _package_version(package: str) -> str:
    try:
        return version(package)
    except PackageNotFoundError:
        return "not_installed"


class IngestionError(ValueError):
    """Raised when an input cannot safely enter the corpus pipeline."""


def _safe_id(value: str, field: str) -> str:
    if not _SAFE_ID.fullmatch(value):
        raise IngestionError(f"{field} must contain only letters, digits, '.', '_' or '-'")
    return value


def _file_sha256(path: Path) -> str:
    digest = hashlib.sha256()
    try:
        with path.open("rb") as handle:
            for block in iter(lambda: handle.read(1024 * 1024), b""):
                digest.update(block)
    except OSError as exc:
        raise IngestionError(f"cannot read input document {path}: {exc}") from exc
    return digest.hexdigest()


def _atomic_write(path: Path, content: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary_path: Path | None = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="w",
            encoding="utf-8",
            dir=path.parent,
            prefix=f".{path.name}.",
            suffix=".tmp",
            delete=False,
        ) as handle:
            temporary_path = Path(handle.name)
            handle.write(content)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temporary_path, path)
    finally:
        if temporary_path is not None and temporary_path.exists():
            temporary_path.unlink()


def _read_catalog(path: Path) -> dict[str, dict[str, Any]]:
    errors = validate_catalog(path)
    if errors:
        raise IngestionError("invalid source catalog: " + "; ".join(errors))
    try:
        catalog = yaml.safe_load(path.read_text(encoding="utf-8"))
    except (OSError, yaml.YAMLError) as exc:
        raise IngestionError(f"cannot read source catalog {path}: {exc}") from exc
    return {entry["source_id"]: entry for entry in catalog["sources"]}


def _validate_chunk_records(records: list[dict[str, Any]]) -> None:
    schema_path = Path(__file__).resolve().parents[3] / "data/schemas/chunk.schema.json"
    try:
        schema = json.loads(schema_path.read_text(encoding="utf-8"))
        jsonschema.Draft202012Validator.check_schema(schema)
    except (OSError, json.JSONDecodeError, jsonschema.SchemaError) as exc:
        raise IngestionError(f"chunk schema is invalid: {exc}") from exc
    validator = jsonschema.Draft202012Validator(
        schema,
        format_checker=jsonschema.FormatChecker(),
    )
    errors = [
        f"chunk {record.get('chunk_id', '<unknown>')}: {error.message}"
        for record in records
        for error in validator.iter_errors(record)
    ]
    if errors:
        raise IngestionError("generated chunk metadata is invalid: " + "; ".join(errors))


class IngestionPipeline:
    def __init__(
        self,
        *,
        embedding_service: EmbeddingService,
        vector_store: VectorStore,
        source_catalog_path: Path = Path("data/sources/source_catalog.yaml"),
        processed_dir: Path = Path("data/processed"),
        chunks_dir: Path = Path("data/chunks"),
        max_chunk_chars: int = 1800,
        overlap_chars: int = 200,
        allow_synthetic_test_fixtures: bool = False,
    ) -> None:
        self.embedding_service = embedding_service
        self.vector_store = vector_store
        self.source_catalog_path = Path(source_catalog_path)
        self.processed_dir = Path(processed_dir)
        self.chunks_dir = Path(chunks_dir)
        self.max_chunk_chars = max_chunk_chars
        self.overlap_chars = overlap_chars
        self.allow_synthetic_test_fixtures = allow_synthetic_test_fixtures

    def run(self, document_path: Path, metadata_path: Path) -> dict[str, Any]:
        document_path = Path(document_path)
        metadata_path = Path(metadata_path)
        errors = validate_metadata(metadata_path, "document")
        if errors:
            raise IngestionError(
                "document metadata validation failed: " + "; ".join(errors)
            )
        try:
            metadata = json.loads(metadata_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            raise IngestionError(f"cannot read document metadata {metadata_path}: {exc}") from exc

        document_id = _safe_id(metadata["document_id"], "document_id")
        sources = _read_catalog(self.source_catalog_path)
        source = sources.get(metadata["source_id"])
        if source is None:
            raise IngestionError(
                f"source_id {metadata['source_id']!r} is not present in the source catalog"
            )
        allowed_rights = set(_CLEARED_RIGHTS)
        if self.allow_synthetic_test_fixtures:
            allowed_rights.add(_SYNTHETIC_TEST_RIGHTS)
        if (
            source["copyright_status"] not in allowed_rights
            or source["verification_status"] != "rights_verified"
            or metadata["copyright_status"] not in allowed_rights
        ):
            raise IngestionError(
                "source and document usage rights must be explicitly verified before ingestion"
            )

        input_sha256 = _file_sha256(document_path)
        metadata_sha256 = _file_sha256(metadata_path)
        LOGGER.info("Extracting document %s", document_id)
        extracted = extract_document(document_path)
        raw_record = {
            "document_id": document_id,
            "source_id": metadata["source_id"],
            "document_metadata": metadata,
            "source_metadata": source,
            "format": extracted.format,
            "pages": [
                {"page_number": page.page_number or "unknown", "text": page.text}
                for page in extracted.pages
            ],
        }
        artifact_stem = f"{document_id}-{input_sha256[:12]}"
        raw_path = self.processed_dir / "raw_extractions" / f"{artifact_stem}.json"
        _atomic_write(
            raw_path,
            json.dumps(raw_record, ensure_ascii=False, indent=2) + "\n",
        )

        LOGGER.info("Cleaning extracted text for %s", document_id)
        segments = [
            TextSegment(
                text=clean_text(page.text),
                page_number=page.page_number,
                chapter_or_section=metadata["chapter_or_section"],
            )
            for page in extracted.pages
            if clean_text(page.text)
        ]
        if not segments:
            raise IngestionError(f"document {document_id} has no text after conservative cleaning")

        LOGGER.info("Creating traceable chunks for %s", document_id)
        chunks = chunk_segments(
            segments,
            source_id=metadata["source_id"],
            document_id=document_id,
            title=metadata["title"],
            author=source["author"],
            edition=metadata["edition"],
            volume=metadata["volume"],
            language=metadata["language"],
            source_type=source["source_type"],
            text_provenance={
                "origin": metadata["text_provenance"]["origin"],
                "method": (
                    f"extract:{extracted.format}; "
                    f"pypdf:{_package_version('pypdf') if extracted.format == 'pdf' else 'not_used'}; "
                    f"clean:NFC+whitespace-v1; "
                    f"recorded:{metadata['text_provenance']['method']}"
                ),
            },
            verification_notes=(
                metadata["verification_notes"]
                + " Extraction does not assess narration authenticity."
            ),
            max_chars=self.max_chunk_chars,
            overlap_chars=self.overlap_chars,
        )
        chunk_records = [chunk.to_dict() for chunk in chunks]
        _validate_chunk_records(chunk_records)
        chunks_path = self.chunks_dir / f"{artifact_stem}.jsonl"
        _atomic_write(
            chunks_path,
            "".join(
                json.dumps(record, ensure_ascii=False, sort_keys=True) + "\n"
                for record in chunk_records
            ),
        )

        LOGGER.info("Generating embeddings for %d chunks", len(chunks))
        vectors = self.embedding_service.embed([chunk.text for chunk in chunks])
        dimensions = validate_embeddings(vectors, expected_count=len(chunks))
        LOGGER.info("Upserting %d vectors into Qdrant", len(chunks))
        self.vector_store.initialize(dimensions)
        self.vector_store.upsert(chunks, vectors)

        report = {
            "status": "complete",
            "generated_at": datetime.now(timezone.utc).isoformat(),
            "source_id": metadata["source_id"],
            "document_id": document_id,
            "input_file": document_path.name,
            "input_sha256": input_sha256,
            "metadata_sha256": metadata_sha256,
            "format": extracted.format,
            "page_count": len(extracted.pages),
            "raw_extraction_file": str(raw_path),
            "chunk_file": str(chunks_path),
            "chunk_count": len(chunks),
            "chunk_ids": [chunk.chunk_id for chunk in chunks],
            "chunking": {
                "max_chars": self.max_chunk_chars,
                "overlap_chars": self.overlap_chars,
                "strategy": "paragraph-sentence-boundaries-v1",
            },
            "embedding_dimensions": dimensions,
            "embedding_model": getattr(
                self.embedding_service, "model_name", "injected embedding service"
            ),
            "tool_versions": {
                "python": sys.version.split()[0],
                "pypdf": (
                    _package_version("pypdf") if extracted.format == "pdf" else "not_used"
                ),
                "qdrant_client": _package_version("qdrant-client"),
                "flag_embedding": (
                    _package_version("FlagEmbedding")
                    if getattr(self.embedding_service, "model_name", None)
                    else "not_used"
                ),
            },
            "qdrant_collection": getattr(
                self.vector_store, "collection_name", "configured vector store"
            ),
        }
        report_path = self.processed_dir / "reports" / f"{artifact_stem}.json"
        report["report_file"] = str(report_path)
        _atomic_write(report_path, json.dumps(report, ensure_ascii=False, indent=2) + "\n")
        return report
