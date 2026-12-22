#!/usr/bin/env python3
"""Run the Phase 2 extraction, chunking, embedding, and Qdrant pipeline."""

from __future__ import annotations

import argparse
import json
import logging
from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from backend.app.core.settings import IngestionSettings
from backend.app.rag.vector_store import QdrantVectorStore
from backend.app.services.embedding_service import BgeM3EmbeddingService
from backend.app.services.ingestion_pipeline import IngestionError, IngestionPipeline


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--input", type=Path, required=True, help="Permitted .pdf or .txt file")
    parser.add_argument(
        "--metadata",
        type=Path,
        required=True,
        help="Validated JSON record matching data/schemas/document.schema.json",
    )
    parser.add_argument("--max-chunk-chars", type=int, default=1800)
    parser.add_argument("--overlap-chars", type=int, default=200)
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")

    try:
        settings = IngestionSettings.from_env()
        pipeline = IngestionPipeline(
            embedding_service=BgeM3EmbeddingService(
                settings.embedding_model,
                device=settings.embedding_device,
                batch_size=settings.embedding_batch_size,
            ),
            vector_store=QdrantVectorStore(
                collection_name=settings.qdrant_collection,
                path=settings.qdrant_path,
                url=settings.qdrant_url,
                api_key=settings.qdrant_api_key,
                embedding_model=settings.embedding_model,
            ),
            source_catalog_path=settings.source_catalog_path,
            processed_dir=settings.processed_dir,
            chunks_dir=settings.chunks_dir,
            max_chunk_chars=args.max_chunk_chars,
            overlap_chars=args.overlap_chars,
        )
        report = pipeline.run(args.input, args.metadata)
    except (IngestionError, OSError, ValueError, RuntimeError) as exc:
        logging.error("Ingestion failed: %s", exc)
        return 1
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
