"""Environment-backed settings for the lightweight ingestion pipeline."""

from __future__ import annotations

from dataclasses import dataclass
import os
from pathlib import Path

import yaml


@dataclass(frozen=True)
class IngestionSettings:
    source_catalog_path: Path
    processed_dir: Path
    chunks_dir: Path
    qdrant_path: Path
    qdrant_url: str | None
    qdrant_api_key: str | None
    qdrant_collection: str
    embedding_model: str
    embedding_device: str | None
    embedding_batch_size: int

    @classmethod
    def from_env(cls) -> "IngestionSettings":
        config_path = Path(__file__).resolve().parents[3] / "configs/settings.yaml"
        try:
            config = yaml.safe_load(config_path.read_text(encoding="utf-8"))
        except (OSError, yaml.YAMLError) as exc:
            raise ValueError(f"cannot load ingestion configuration {config_path}: {exc}") from exc
        ingestion = config.get("ingestion", {})
        qdrant = ingestion.get("qdrant", {})
        embedding = ingestion.get("embedding", {})

        def configured(env_name: str, default: str | Path) -> str:
            return os.getenv(env_name) or str(default)

        batch_size = int(
            os.getenv("EMBEDDING_BATCH_SIZE", str(embedding.get("batch_size", 8)))
        )
        if batch_size < 1:
            raise ValueError("EMBEDDING_BATCH_SIZE must be a positive integer")
        data_dir_env = os.getenv("SEERAH_DATA_DIR")
        data_dir = Path(
            data_dir_env or ingestion.get("data_dir", "data")
        )
        catalog_default = (
            data_dir / "sources/source_catalog.yaml"
            if data_dir_env
            else ingestion.get("source_catalog_path", data_dir / "sources/source_catalog.yaml")
        )
        processed_default = (
            data_dir / "processed"
            if data_dir_env
            else ingestion.get("processed_dir", data_dir / "processed")
        )
        chunks_default = (
            data_dir / "chunks"
            if data_dir_env
            else ingestion.get("chunks_dir", data_dir / "chunks")
        )
        qdrant_default = (
            data_dir / "vector_store"
            if data_dir_env
            else qdrant.get("path", data_dir / "vector_store")
        )
        return cls(
            source_catalog_path=Path(
                configured("SOURCE_CATALOG_PATH", catalog_default)
            ),
            processed_dir=Path(
                configured("PROCESSED_DATA_DIR", processed_default)
            ),
            chunks_dir=Path(
                configured("CHUNKS_DATA_DIR", chunks_default)
            ),
            qdrant_path=Path(
                configured("QDRANT_PATH", qdrant_default)
            ),
            qdrant_url=os.getenv("QDRANT_URL") or None,
            qdrant_api_key=os.getenv("QDRANT_API_KEY") or None,
            qdrant_collection=configured(
                "QDRANT_COLLECTION", qdrant.get("collection", "seerah_chunks")
            ),
            embedding_model=configured(
                "EMBEDDING_MODEL", embedding.get("model", "BAAI/bge-m3")
            ),
            embedding_device=os.getenv("EMBEDDING_DEVICE") or None,
            embedding_batch_size=batch_size,
        )
