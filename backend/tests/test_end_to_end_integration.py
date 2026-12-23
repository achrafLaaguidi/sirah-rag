from __future__ import annotations

from contextlib import contextmanager
import json
import math
import os
from pathlib import Path
import re
import tempfile
from typing import Iterator
from unittest.mock import patch
import unittest

from fastapi.testclient import TestClient
import yaml

from backend.app.api.api_settings import ApiSettings
from backend.app.api.schemas.responses import ChatResponse
from backend.app.api.main import create_app
from backend.app.core.settings import IngestionSettings
from backend.app.rag.vector_store import QdrantVectorStore
from backend.app.services.semantic_chunking import ChunkRecord


ROOT = Path(__file__).resolve().parents[2]
TEST_API_KEY = "synthetic-integration-key"
EMBEDDING_DIMENSIONS = 16
FEATURES = {
    "hijrah": 0,
    "migration": 1,
    "journey": 1,
    "astronomy": 2,
    "stars": 2,
}


class DeterministicEmbedding:
    """Small lexical vector adapter; it does not load BGE-M3."""

    def __init__(self, model_name: str, **_kwargs: object) -> None:
        self.model_name = model_name
        self.calls: list[list[str]] = []

    def embed(self, texts: list[str]) -> list[list[float]]:
        self.calls.append(list(texts))
        vectors = []
        for text in texts:
            vector = [0.0] * EMBEDDING_DIMENSIONS
            for token in re.findall(r"[a-z0-9]+", text.lower()):
                feature = FEATURES.get(token)
                if feature is not None:
                    vector[feature] += 1.0
            if not any(vector):
                vector[-1] = 1.0
            norm = math.sqrt(sum(value * value for value in vector))
            if norm:
                vector = [value / norm for value in vector]
            vectors.append(vector)
        return vectors


def _chunk(chunk_id: str, text: str, page_start: int) -> ChunkRecord:
    return ChunkRecord(
        chunk_id=chunk_id,
        source_id="synthetic_source_integration",
        document_id="synthetic_document_integration",
        title="Synthetic integration fixture",
        author="Synthetic fixture author",
        edition="synthetic fixture",
        volume=1,
        page_start=page_start,
        page_end=page_start + 1,
        chapter_or_section="Synthetic section",
        text=text,
        chunk_index=page_start,
        reliability_status="not_assessed",
        source_type="modern_research_educational_references",
        language="en",
        text_provenance={
            "origin": "synthetic integration fixture",
            "document_location": f"pages {page_start}-{page_start + 1}",
            "method": "test",
        },
        verification_notes="Synthetic fixture; not a historical quotation.",
        book_title="Synthetic integration fixture",
        original_arabic_text="unknown",
    )


def _synthetic_catalog_path(directory: Path) -> Path:
    catalog = yaml.safe_load(
        (ROOT / "data/sources/source_catalog.yaml").read_text(encoding="utf-8")
    )
    catalog["sources"] = [
        {
            "source_id": "synthetic_source_integration",
            "title_ar": "مصدر اختباري",
            "title_original": "Synthetic integration fixture",
            "author": "Synthetic fixture author",
            "death_year_hijri": "unknown",
            "source_type": "modern_research_educational_references",
            "language": "en",
            "edition": "synthetic fixture",
            "publisher": "synthetic fixture",
            "publication_year": "unknown",
            "volume_count": 1,
            "reliability_notes": "Synthetic test data only.",
            "copyright_status": "synthetic_test_fixture",
            "source_url": "unknown",
            "access_date": "unknown",
            "verification_status": "not_verified",
        }
    ]
    path = directory / "source_catalog.yaml"
    path.write_text(yaml.safe_dump(catalog, allow_unicode=True), encoding="utf-8")
    return path


@contextmanager
def _configured_client() -> Iterator[
    tuple[TestClient, list[DeterministicEmbedding], list[dict], Path]
]:
    embedders: list[DeterministicEmbedding] = []
    outgoing_requests: list[dict] = []
    with tempfile.TemporaryDirectory() as temporary_directory:
        root = Path(temporary_directory)
        catalog_path = _synthetic_catalog_path(root)
        environment = {
            # These end-to-end cases intentionally exercise the Qdrant path.
            # Shamela is the application default and is covered by dedicated tests.
            "RETRIEVAL_PROVIDER": "qdrant",
            "SOURCE_CATALOG_PATH": str(catalog_path),
            "PROCESSED_DATA_DIR": str(root / "processed"),
            "CHUNKS_DATA_DIR": str(root / "chunks"),
            "QDRANT_PATH": str(root / "unused-qdrant-path"),
            "QDRANT_URL": "",
            "QDRANT_API_KEY": "",
            "QDRANT_COLLECTION": "synthetic_http_rag_integration",
            "EMBEDDING_MODEL": "synthetic-lexical-v1",
            "EMBEDDING_BATCH_SIZE": "2",
            "LLM_PROVIDER": "remote",
            "LLM_API_URL": "https://llm.example.test/v1",
            "LLM_API_KEY": TEST_API_KEY,
            "LLM_MODEL": "synthetic-integration-model",
            "LLM_TIMEOUT": "5",
            "LLM_MAX_RETRIES": "0",
            "API_DEFAULT_LANGUAGE": "en",
            "API_REQUEST_TIMEOUT_SECONDS": "10",
        }

        def make_embedding(model_name: str, **kwargs: object) -> DeterministicEmbedding:
            embedding = DeterministicEmbedding(model_name, **kwargs)
            embedders.append(embedding)
            return embedding

        def fake_http_response(request, *, timeout):
            body = json.loads(request.data)
            outgoing_requests.append(
                {
                    "url": request.full_url,
                    "authorization": request.get_header("Authorization"),
                    "timeout": timeout,
                    "body": body,
                }
            )

            class Response:
                def __enter__(self):
                    return self

                def __exit__(self, *_args):
                    return None

                def read(self):
                    return json.dumps(
                        {
                            "model": "synthetic-integration-model",
                            "choices": [
                                {
                                    "message": {
                                        "content": json.dumps(
                                            {
                                                "answer": (
                                                    "The synthetic passage describes "
                                                    "a migration journey [E1]."
                                                ),
                                                "citation_ids": ["E1"],
                                                "uncertainty_notes": [],
                                                "conflicting_accounts": [],
                                            }
                                        )
                                    }
                                }
                            ],
                            "usage": {"total_tokens": 12},
                        }
                    ).encode("utf-8")

            return Response()

        with (
            patch.dict(os.environ, environment, clear=True),
            patch(
                "backend.app.api.dependencies.BgeM3EmbeddingService",
                side_effect=make_embedding,
            ),
            patch(
                "backend.app.rag.llm_client.urlopen",
                side_effect=fake_http_response,
            ),
        ):
            settings = IngestionSettings.from_env()
            seed_store = QdrantVectorStore(
                collection_name=settings.qdrant_collection,
                path=settings.qdrant_path,
                embedding_model=settings.embedding_model,
            )
            chunks = [
                _chunk(
                    "synthetic_hijrah_chunk",
                    "The Hijrah migration journey went from Mecca to Medina.",
                    12,
                ),
                _chunk(
                    "synthetic_astronomy_chunk",
                    "Astronomy describes stars and their distant systems.",
                    30,
                ),
            ]
            seed_vectors = DeterministicEmbedding(settings.embedding_model).embed(
                [chunk.text for chunk in chunks]
            )
            try:
                seed_store.initialize(EMBEDDING_DIMENSIONS)
                seed_store.upsert(chunks, seed_vectors)
            finally:
                seed_store.close()

            app = create_app(
                settings=ApiSettings(
                    request_timeout_seconds=10,
                    cors_origins=("http://localhost:3000",),
                )
            )
            try:
                with TestClient(app) as client:
                    yield (
                        client,
                        embedders,
                        outgoing_requests,
                        settings.qdrant_path,
                    )
            finally:
                service = app.state.answer_generation_service
                if service is not None:
                    service.retriever.vector_store.close()


class HttpToRagIntegrationTests(unittest.TestCase):
    def test_http_request_uses_production_wiring_and_returns_qdrant_citation(self):
        # Real FastAPI, production dependency construction, retrieval, in-memory
        # Qdrant, answer generation, and LLM client; only embeddings and the
        # external LLM HTTP response are controlled test boundaries.
        with _configured_client() as (
            client,
            embedders,
            outgoing_requests,
            qdrant_path,
        ):
            response = client.post(
                "/api/v1/chat",
                json={
                    "question": "What happened during the Hijrah?",
                    "language": "en",
                    "top_k": 3,
                },
            )

            self.assertEqual(response.status_code, 200, response.text)
            payload = response.json()
            ChatResponse.model_validate(payload)
            self.assertEqual(payload["status"], "answered")
            self.assertEqual(payload["language"], "en")
            self.assertTrue(payload["conversation_id"])
            service = client.app.state.answer_generation_service
            self.assertIsInstance(service.retriever.vector_store, QdrantVectorStore)
            self.assertEqual(service.retriever.vector_store.path, qdrant_path)
            self.assertIsNone(service.retriever.vector_store.url)
            self.assertEqual(
                service.retriever.vector_store.inspect()["points_count"],
                2,
            )
            self.assertEqual(
                embedders[0].calls,
                [["What happened during the Hijrah?"]],
            )

            self.assertEqual(len(outgoing_requests), 1)
            request = outgoing_requests[0]
            self.assertEqual(
                request["url"],
                "https://llm.example.test/v1/chat/completions",
            )
            self.assertEqual(
                request["authorization"],
                f"Bearer {TEST_API_KEY}",
            )
            self.assertEqual(request["body"]["model"], "synthetic-integration-model")
            self.assertEqual(request["body"]["messages"][1]["role"], "user")
            generation_payload = json.loads(request["body"]["messages"][1]["content"])
            self.assertEqual(generation_payload["answer_language"], "en")
            self.assertEqual(
                [item["chunk_id"] for item in generation_payload["evidence"]],
                ["synthetic_hijrah_chunk"],
            )
            self.assertIn(
                "The Hijrah migration journey",
                generation_payload["evidence"][0]["text"],
            )

            self.assertEqual(
                payload["answer"],
                "The synthetic passage describes a migration journey [E1].",
            )
            self.assertEqual(len(payload["citations"]), 1)
            citation = payload["citations"][0]
            self.assertEqual(citation["chunk_id"], "synthetic_hijrah_chunk")
            self.assertEqual(citation["source_id"], "synthetic_source_integration")
            self.assertEqual(
                citation["document_id"],
                "synthetic_document_integration",
            )
            self.assertEqual(citation["page_start"], 12)
            self.assertEqual(citation["page_end"], 13)
            self.assertEqual(
                citation["quote"],
                generation_payload["evidence"][0]["text"],
            )
            self.assertTrue(citation["provenance_complete"])
            self.assertNotIn("synthetic_astronomy_chunk", response.text)
            self.assertNotIn(TEST_API_KEY, response.text)

    def test_http_request_with_no_relevant_qdrant_evidence_skips_llm(self):
        with _configured_client() as (
            client,
            embedders,
            outgoing_requests,
            qdrant_path,
        ):
            response = client.post(
                "/api/v1/chat",
                json={
                    "question": "What happened in Atlantis?",
                    "language": "en",
                    "top_k": 3,
                },
            )

            self.assertEqual(response.status_code, 200, response.text)
            payload = response.json()
            self.assertEqual(payload["status"], "insufficient_evidence")
            self.assertEqual(payload["language"], "en")
            self.assertIn("not provide enough evidence", payload["answer"])
            self.assertEqual(payload["citations"], [])
            self.assertEqual(outgoing_requests, [])
            service = client.app.state.answer_generation_service
            self.assertIsInstance(service.retriever.vector_store, QdrantVectorStore)
            self.assertEqual(service.retriever.vector_store.path, qdrant_path)
            self.assertIsNone(service.retriever.vector_store.url)
            self.assertEqual(
                service.retriever.vector_store.inspect()["points_count"],
                2,
            )
            self.assertEqual(
                embedders[0].calls,
                [["What happened in Atlantis?"]],
            )


if __name__ == "__main__":
    unittest.main()
