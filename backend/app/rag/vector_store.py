"""Qdrant adapter for stable, traceable chunk vector storage."""

from __future__ import annotations

from dataclasses import dataclass
import uuid
from pathlib import Path
from typing import Any, Protocol

from backend.app.services.embedding_service import validate_embeddings
from backend.app.services.semantic_chunking import ChunkRecord


_POINT_NAMESPACE = uuid.UUID("cc50f73f-5171-4ad0-a51f-95bdc0f1f230")


@dataclass(frozen=True)
class SearchResult:
    chunk_id: str
    score: float
    payload: dict[str, Any]


class VectorStore(Protocol):
    def initialize(self, dimensions: int) -> None: ...

    def upsert(self, chunks: list[ChunkRecord], vectors: list[list[float]]) -> None: ...

    def search(
        self,
        vector: list[float],
        *,
        limit: int = 10,
        source_ids: list[str] | None = None,
        filters: dict[str, str | int | list[str | int]] | None = None,
        score_threshold: float | None = None,
    ) -> list[SearchResult]: ...


class QdrantVectorStore:
    """Use Qdrant local mode by default, or a configured remote Qdrant URL."""

    def __init__(
        self,
        *,
        collection_name: str = "seerah_chunks",
        path: Path | None = Path("data/vector_store"),
        url: str | None = None,
        api_key: str | None = None,
        client: Any | None = None,
        upsert_batch_size: int = 128,
        embedding_model: str | None = None,
    ) -> None:
        if not collection_name:
            raise ValueError("collection_name must not be empty")
        if upsert_batch_size < 1:
            raise ValueError("upsert_batch_size must be positive")
        if url and path is not None:
            path = None
        self.collection_name = collection_name
        self.path = Path(path) if path is not None else None
        self.url = url
        self.api_key = api_key
        self.upsert_batch_size = upsert_batch_size
        self.embedding_model = embedding_model
        self._client = client
        self._models: Any | None = None
        self._dimensions: int | None = None

    def _connect(self) -> tuple[Any, Any]:
        if self._client is None:
            try:
                from qdrant_client import QdrantClient, models
            except ImportError as exc:
                raise RuntimeError(
                    "Qdrant support requires qdrant-client; install the vector dependencies"
                ) from exc
            if self.url:
                self._client = QdrantClient(url=self.url, api_key=self.api_key)
            else:
                if self.path is None:
                    raise ValueError("a local Qdrant path or remote URL is required")
                self.path.parent.mkdir(parents=True, exist_ok=True)
                self._client = QdrantClient(path=str(self.path))
            self._models = models
        elif self._models is None:
            try:
                from qdrant_client import models
            except ImportError as exc:
                raise RuntimeError("qdrant-client is required to build Qdrant queries") from exc
            self._models = models
        return self._client, self._models

    def initialize(self, dimensions: int) -> None:
        if dimensions < 1:
            raise ValueError("vector dimensions must be positive")
        client, models = self._connect()
        if client.collection_exists(self.collection_name):
            info = client.get_collection(self.collection_name)
            existing_dimensions = info.config.params.vectors.size
            if existing_dimensions != dimensions:
                raise ValueError(
                    f"collection {self.collection_name!r} has vector size "
                    f"{existing_dimensions}, requested {dimensions}"
                )
        else:
            client.create_collection(
                collection_name=self.collection_name,
                vectors_config=models.VectorParams(
                    size=dimensions,
                    distance=models.Distance.COSINE,
                ),
            )
        self._dimensions = dimensions

    def upsert(self, chunks: list[ChunkRecord], vectors: list[list[float]]) -> None:
        if len(chunks) != len(vectors):
            raise ValueError("chunk and vector counts must match")
        if not chunks:
            return
        client, models = self._connect()
        if self._dimensions is None:
            raise RuntimeError("initialize the Qdrant collection before upserting")
        validate_embeddings(
            vectors,
            expected_count=len(chunks),
            dimensions=self._dimensions,
        )
        chunk_ids = [chunk.chunk_id for chunk in chunks]
        if len(chunk_ids) != len(set(chunk_ids)):
            raise ValueError("duplicate chunk IDs in upsert batch")

        points = []
        for chunk, vector in zip(chunks, vectors):
            if len(vector) != self._dimensions:
                raise ValueError(
                    f"chunk {chunk.chunk_id} vector has {len(vector)} dimensions; "
                    f"expected {self._dimensions}"
                )
            payload = chunk.to_dict()
            if self.embedding_model:
                payload["_embedding_model"] = self.embedding_model
                payload["_embedding_dimensions"] = self._dimensions
            points.append(
                models.PointStruct(
                    id=str(uuid.uuid5(_POINT_NAMESPACE, chunk.chunk_id)),
                    vector=vector,
                    payload=payload,
                )
            )
        for offset in range(0, len(points), self.upsert_batch_size):
            client.upsert(
                collection_name=self.collection_name,
                points=points[offset : offset + self.upsert_batch_size],
                wait=True,
            )

    def search(
        self,
        vector: list[float],
        *,
        limit: int = 10,
        source_ids: list[str] | None = None,
        filters: dict[str, str | int | list[str | int]] | None = None,
        score_threshold: float | None = None,
    ) -> list[SearchResult]:
        if limit < 1:
            raise ValueError("limit must be positive")
        client, models = self._connect()
        if self._dimensions is None:
            raise RuntimeError("initialize the Qdrant collection before searching")
        validate_embeddings([vector], expected_count=1, dimensions=self._dimensions)

        conditions = []
        if source_ids:
            conditions.append(
                models.FieldCondition(
                    key="source_id",
                    match=models.MatchAny(any=source_ids),
                )
            )
        for key, value in (filters or {}).items():
            match = (
                models.MatchAny(any=value)
                if isinstance(value, list)
                else models.MatchValue(value=value)
            )
            conditions.append(models.FieldCondition(key=key, match=match))
        query_filter = models.Filter(must=conditions) if conditions else None
        response = client.query_points(
            collection_name=self.collection_name,
            query=vector,
            query_filter=query_filter,
            limit=limit,
            with_payload=True,
            score_threshold=score_threshold,
        )
        return [
            SearchResult(
                chunk_id=str(point.payload["chunk_id"]),
                score=float(point.score),
                payload=point.payload,
            )
            for point in response.points
        ]

    def inspect(self) -> dict[str, Any]:
        client, _ = self._connect()
        if not client.collection_exists(self.collection_name):
            return {"collection_name": self.collection_name, "exists": False}
        info = client.get_collection(self.collection_name)
        return {
            "collection_name": self.collection_name,
            "exists": True,
            "points_count": info.points_count,
            "status": str(info.status),
            "vector_size": info.config.params.vectors.size,
        }

    def close(self) -> None:
        if self._client is not None:
            self._client.close()
