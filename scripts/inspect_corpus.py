#!/usr/bin/env python3
"""Summarize local ingestion artifacts and the configured Qdrant collection."""

from __future__ import annotations

from collections import Counter
import json
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from backend.app.core.settings import IngestionSettings
from backend.app.rag.vector_store import QdrantVectorStore


def collect_artifact_stats(chunks_dir: Path, reports_dir: Path) -> dict:
    source_chunks: Counter[str] = Counter()
    document_chunks: Counter[str] = Counter()
    chunk_count = 0
    for chunk_path in sorted(Path(chunks_dir).glob("*.jsonl")):
        with chunk_path.open(encoding="utf-8") as chunks:
            for line_number, line in enumerate(chunks, start=1):
                try:
                    record = json.loads(line)
                except json.JSONDecodeError as exc:
                    raise ValueError(
                        f"{chunk_path}:{line_number}: invalid JSONL chunk"
                    ) from exc
                source_id = record.get("source_id")
                document_id = record.get("document_id")
                if not isinstance(source_id, str) or not isinstance(document_id, str):
                    raise ValueError(
                        f"{chunk_path}:{line_number}: chunk lacks source/document ID"
                    )
                source_chunks[source_id] += 1
                document_chunks[document_id] += 1
                chunk_count += 1

    documents: list[dict] = []
    report_pages = 0
    report_chunks = 0
    for report_path in sorted(Path(reports_dir).glob("*.json")):
        report = json.loads(report_path.read_text(encoding="utf-8"))
        if report.get("status") != "complete":
            continue
        pages = report.get("page_count")
        chunks = report.get("chunk_count")
        if not isinstance(pages, int) or not isinstance(chunks, int):
            raise ValueError(f"{report_path}: complete report lacks page/chunk counts")
        report_pages += pages
        report_chunks += chunks
        documents.append(
            {
                "source_id": report.get("source_id", "unknown"),
                "document_id": report.get("document_id", "unknown"),
                "format": report.get("format", "unknown"),
                "page_count": pages,
                "chunk_count": chunks,
                "embedding_dimensions": report.get("embedding_dimensions"),
                "embedding_model": report.get("embedding_model"),
            }
        )
    return {
        "document_count": len(documents),
        "page_count_from_reports": report_pages,
        "chunk_count": chunk_count,
        "chunk_count_from_reports": report_chunks,
        "chunks_by_source_id": dict(sorted(source_chunks.items())),
        "chunks_by_document_id": dict(sorted(document_chunks.items())),
        "documents": documents,
    }


def main() -> int:
    settings = IngestionSettings.from_env()
    stats = collect_artifact_stats(
        settings.chunks_dir,
        settings.processed_dir / "reports",
    )
    store = QdrantVectorStore(
        collection_name=settings.qdrant_collection,
        path=settings.qdrant_path,
        url=settings.qdrant_url,
        api_key=settings.qdrant_api_key,
        embedding_model=settings.embedding_model,
    )
    try:
        if settings.qdrant_url or settings.qdrant_path.exists():
            qdrant = store.inspect()
        else:
            qdrant = {
                "collection_name": settings.qdrant_collection,
                "exists": False,
            }
    finally:
        store.close()
    print(
        json.dumps(
            {
                "artifacts": stats,
                "qdrant": qdrant,
            },
            ensure_ascii=False,
            indent=2,
        )
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
