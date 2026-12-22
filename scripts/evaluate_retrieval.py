#!/usr/bin/env python3
"""Evaluate retrieval against labeled JSON cases; labels are not authenticity claims."""

from __future__ import annotations

import argparse
from datetime import datetime, timezone
import hashlib
import json
import logging
from pathlib import Path
import re
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from backend.app.core.settings import IngestionSettings
from backend.app.rag.evaluation import evaluate_dataset, load_evaluation_dataset
from backend.app.rag.retrieval import RetrievalFilters, RetrievalService
from backend.app.rag.vector_store import QdrantVectorStore
from backend.app.services.embedding_service import BgeM3EmbeddingService
from backend.app.services.semantic_chunking import ChunkRecord


LOGGER = logging.getLogger(__name__)
_SYNTHETIC_VECTOR_SIZE = 64


class SyntheticHashEmbeddingService:
    """Deterministic smoke-only vectors; never suitable for production retrieval."""

    model_name = "synthetic-hash-v1"

    def embed(self, texts: list[str]) -> list[list[float]]:
        vectors: list[list[float]] = []
        for text in texts:
            vector = [0.0] * _SYNTHETIC_VECTOR_SIZE
            for token in re.findall(r"\w+", text.casefold(), flags=re.UNICODE):
                digest = hashlib.sha256(token.encode("utf-8")).digest()
                index = int.from_bytes(digest[:4], "big") % _SYNTHETIC_VECTOR_SIZE
                sign = 1.0 if digest[4] & 1 else -1.0
                vector[index] += sign
            vectors.append(vector)
        return vectors


def build_synthetic_retriever(dataset):
    if dataset.dataset_type != "synthetic":
        raise ValueError("--synthetic-smoke can only run a synthetic dataset")
    from qdrant_client import QdrantClient

    embedder = SyntheticHashEmbeddingService()
    source_catalog = {}
    chunks: list[ChunkRecord] = []
    seen_chunks: set[str] = set()
    for case in dataset.cases:
        source_ids = case["relevant_source_ids"] or [
            f"synthetic_source_{case['question_id']}"
        ]
        for source_id in source_ids:
            source_catalog[source_id] = {
                "source_id": source_id,
                "title_ar": "مصدر تجريبي",
                "title_original": "Synthetic fixture",
                "author": "Synthetic fixture author",
                "source_type": "modern_research_educational_references",
                "edition": "synthetic",
                "copyright_status": "synthetic_test_fixture",
                "verification_status": "rights_verified",
            }
        chunk_ids = case["relevant_chunk_ids"] or [
            f"synthetic_chunk_{case['question_id']}"
        ]
        expected = {
            entry["chunk_id"]: entry
            for entry in case.get("expected_references", [])
        }
        for index, chunk_id in enumerate(chunk_ids):
            if chunk_id in seen_chunks:
                continue
            seen_chunks.add(chunk_id)
            source_id = source_ids[min(index, len(source_ids) - 1)]
            reference = expected.get(chunk_id, {})
            page_start = reference.get("page_start", "unknown")
            page_end = reference.get("page_end", page_start)
            chapter = reference.get("chapter", "Synthetic section")
            chunks.append(
                ChunkRecord(
                    chunk_id=chunk_id,
                    source_id=source_id,
                    document_id=f"synthetic_document_{case['question_id']}",
                    title="Synthetic evaluation document",
                    author="Synthetic fixture author",
                    edition="synthetic",
                    volume=1,
                    page_start=page_start,
                    page_end=page_end,
                    chapter_or_section=chapter,
                    text=case["query"],
                    chunk_index=index,
                    reliability_status="not_assessed",
                    source_type="modern_research_educational_references",
                    language=case["language"],
                    text_provenance={
                        "origin": "synthetic evaluation fixture",
                        "document_location": f"page {page_start}",
                        "method": "deterministic smoke fixture",
                    },
                    verification_notes=(
                        "Synthetic test content only; not a historical quotation."
                    ),
                    book_title="Synthetic evaluation document",
                    original_arabic_text=case["query"],
                )
            )
    store = QdrantVectorStore(
        collection_name="synthetic_retrieval_smoke",
        path=None,
        client=QdrantClient(":memory:"),
        embedding_model=embedder.model_name,
    )
    vectors = embedder.embed([chunk.text for chunk in chunks])
    store.initialize(_SYNTHETIC_VECTOR_SIZE)
    store.upsert(chunks, vectors)
    return RetrievalService(
        embedding_service=embedder,
        vector_store=store,
        source_catalog=source_catalog,
    ), store


def build_configured_retriever(settings: IngestionSettings):
    embedder = BgeM3EmbeddingService(
        settings.embedding_model,
        device=settings.embedding_device,
        batch_size=settings.embedding_batch_size,
    )
    store = QdrantVectorStore(
        collection_name=settings.qdrant_collection,
        path=settings.qdrant_path,
        url=settings.qdrant_url,
        api_key=settings.qdrant_api_key,
        embedding_model=settings.embedding_model,
    )
    return (
        RetrievalService(
            embedding_service=embedder,
            vector_store=store,
            source_catalog_path=settings.source_catalog_path,
        ),
        store,
    )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--dataset",
        type=Path,
        default=ROOT / "data/evaluation/synthetic_retrieval.json",
        help="Evaluation dataset JSON",
    )
    parser.add_argument(
        "--output",
        type=Path,
        help="JSON report output path (default: ignored data/evaluation/reports/)",
    )
    parser.add_argument("--k", type=int, nargs="+", default=[1, 3, 5])
    parser.add_argument("--score-threshold", type=float)
    parser.add_argument("--source-id", action="append", default=[])
    parser.add_argument("--document-id", action="append", default=[])
    parser.add_argument("--source-type", action="append", default=[])
    parser.add_argument(
        "--synthetic-smoke",
        action="store_true",
        help="Use an in-memory synthetic-only index and deterministic test vectors; no model download",
    )
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")

    store = None
    try:
        dataset = load_evaluation_dataset(args.dataset)
        if not re.fullmatch(r"[a-z0-9]+(?:_[a-z0-9]+)*", dataset.dataset_id):
            raise ValueError("dataset_id must contain lowercase letters, digits, or underscores")
        if not args.k or any(k < 1 or k > 100 for k in args.k):
            raise ValueError("each K value must be between 1 and 100")
        filters = RetrievalFilters(
            source_ids=tuple(args.source_id),
            document_ids=tuple(args.document_id),
            source_types=tuple(args.source_type),
        )
        if args.synthetic_smoke:
            retriever, store = build_synthetic_retriever(dataset)
            execution_mode = "synthetic_smoke"
            model_name = SyntheticHashEmbeddingService.model_name
        else:
            settings = IngestionSettings.from_env()
            retriever, store = build_configured_retriever(settings)
            execution_mode = "configured_qdrant_and_bge_m3"
            model_name = settings.embedding_model
        report = evaluate_dataset(
            dataset,
            retriever,
            k_values=args.k,
            score_threshold=args.score_threshold,
            filters=filters,
        )
        report["execution_mode"] = execution_mode
        report["embedding_model"] = model_name
        report["retrieval_filters"] = {
            "source_ids": args.source_id,
            "document_ids": args.document_id,
            "source_types": args.source_type,
        }
        report["generated_at"] = datetime.now(timezone.utc).isoformat()
        output_path = args.output or (
            ROOT / "data/evaluation/reports" / f"{dataset.dataset_id}.json"
        )
        output_path.parent.mkdir(parents=True, exist_ok=True)
        output_path.write_text(
            json.dumps(report, ensure_ascii=False, indent=2) + "\n",
            encoding="utf-8",
        )
    except (OSError, ValueError, RuntimeError, KeyError) as exc:
        LOGGER.error("Retrieval evaluation failed: %s", exc)
        if store is not None:
            store.close()
        return 1
    if store is not None:
        store.close()
    print(json.dumps(report, ensure_ascii=False, indent=2))
    print(f"Report written to {output_path}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
