"""Lazy BGE-M3 embedding adapter with bounded input and output validation."""

from __future__ import annotations

import math
from typing import Any, Protocol


BGE_M3_DIMENSIONS = 1024
BGE_M3_MAX_TOKENS = 8192


class EmbeddingService(Protocol):
    def embed(self, texts: list[str]) -> list[list[float]]:
        """Return one finite dense vector per input text."""


def validate_embeddings(
    vectors: list[list[float]],
    *,
    expected_count: int,
    dimensions: int | None = None,
) -> int:
    if len(vectors) != expected_count:
        raise ValueError(
            f"embedding count mismatch: expected {expected_count}, got {len(vectors)}"
        )
    if expected_count == 0:
        return dimensions or 0
    actual_dimensions = len(vectors[0])
    if actual_dimensions == 0 or (dimensions is not None and actual_dimensions != dimensions):
        raise ValueError(
            f"invalid embedding dimensions: expected {dimensions}, got {actual_dimensions}"
        )
    for row_index, vector in enumerate(vectors):
        if len(vector) != actual_dimensions:
            raise ValueError(f"embedding {row_index} has inconsistent dimensions")
        if any(not math.isfinite(float(value)) for value in vector):
            raise ValueError(f"embedding {row_index} contains a non-finite value")
        if not any(float(value) != 0.0 for value in vector):
            raise ValueError(f"embedding {row_index} is a zero vector")
    return actual_dimensions


class BgeM3EmbeddingService:
    """Generate normalized BGE-M3 dense vectors; the model loads on first use."""

    def __init__(
        self,
        model_name: str = "BAAI/bge-m3",
        *,
        device: str | None = None,
        batch_size: int = 8,
        max_tokens: int = BGE_M3_MAX_TOKENS,
        model: Any | None = None,
    ) -> None:
        if batch_size < 1:
            raise ValueError("batch_size must be positive")
        if max_tokens < 3 or max_tokens > BGE_M3_MAX_TOKENS:
            raise ValueError(f"max_tokens must be between 3 and {BGE_M3_MAX_TOKENS}")
        self.model_name = model_name
        self.device = device
        self.batch_size = batch_size
        self.max_tokens = max_tokens
        self._model = model

    def _load_model(self) -> Any:
        if self._model is None:
            try:
                from FlagEmbedding import BGEM3FlagModel
            except ImportError as exc:
                raise RuntimeError(
                    "BGE-M3 requires the optional FlagEmbedding package; install it "
                    "in a Colab or GPU environment before generating embeddings"
                ) from exc
            options: dict[str, Any] = {"use_fp16": self.device in {"cuda", "gpu"}}
            if self.device:
                options["devices"] = self.device
            self._model = BGEM3FlagModel(self.model_name, **options)
        return self._model

    def _split_long_text(self, text: str, tokenizer: Any) -> list[tuple[str, int]]:
        token_ids = tokenizer.encode(text, add_special_tokens=False)
        window_size = self.max_tokens - 2
        if len(token_ids) <= window_size:
            return [(text, max(1, len(token_ids)))]
        pieces: list[tuple[str, int]] = []
        for offset in range(0, len(token_ids), window_size):
            token_window = token_ids[offset : offset + window_size]
            if not token_window:
                continue
            pieces.append(
                (tokenizer.decode(token_window, skip_special_tokens=True), len(token_window))
            )
        return pieces

    def embed(self, texts: list[str]) -> list[list[float]]:
        if not texts:
            return []
        if any(not isinstance(text, str) or not text.strip() for text in texts):
            raise ValueError("embedding input texts must be non-empty strings")

        model = self._load_model()
        tokenizer = model.tokenizer
        pieces_by_text = [self._split_long_text(text, tokenizer) for text in texts]
        flattened = [piece for groups in pieces_by_text for piece, _ in groups]
        encoded = model.encode(
            flattened,
            batch_size=self.batch_size,
            max_length=self.max_tokens,
            return_dense=True,
            return_sparse=False,
            return_colbert_vecs=False,
        )
        dense_vectors = encoded["dense_vecs"]
        rows = dense_vectors.tolist() if hasattr(dense_vectors, "tolist") else dense_vectors
        validate_embeddings(rows, expected_count=len(flattened), dimensions=BGE_M3_DIMENSIONS)

        result: list[list[float]] = []
        cursor = 0
        for pieces in pieces_by_text:
            selected = rows[cursor : cursor + len(pieces)]
            cursor += len(pieces)
            weights = [token_count for _, token_count in pieces]
            total_weight = sum(weights)
            combined = [
                sum(float(row[column]) * weight for row, weight in zip(selected, weights))
                / total_weight
                for column in range(BGE_M3_DIMENSIONS)
            ]
            norm = math.sqrt(sum(value * value for value in combined))
            if not math.isfinite(norm) or norm == 0:
                raise ValueError("BGE-M3 produced an invalid aggregate vector")
            result.append([value / norm for value in combined])

        validate_embeddings(
            result,
            expected_count=len(texts),
            dimensions=BGE_M3_DIMENSIONS,
        )
        return result
