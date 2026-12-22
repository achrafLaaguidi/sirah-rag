from __future__ import annotations

import json
import sys
import time
from pathlib import Path
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from fastapi.testclient import TestClient

from backend.app.api.api_settings import ApiSettings
from backend.app.api.main import create_app
from backend.app.rag.answer_generation import AnswerGenerationService
from backend.app.rag.llm_client import (
    ChatCompletion,
    LLMClientError,
    LLMClientTimeoutError,
)
from backend.app.rag.retrieval import Evidence, RetrievalError, RetrievalResponse


def _evidence() -> Evidence:
    return Evidence(
        chunk_id="synthetic-chunk-001",
        source_id="synthetic-source-001",
        document_id="synthetic-document-001",
        title="Synthetic test source",
        author="Synthetic test author",
        chapter="Synthetic section",
        volume=1,
        page_start=12,
        page_end=13,
        text="Fictional test evidence; this is not a Seerah quotation.",
        score=0.91,
        reliability_status="not_assessed",
        source_type="modern_research_educational_references",
        source_metadata={"source_id": "synthetic-source-001"},
        provenance_complete=True,
        missing_provenance=(),
        rank=1,
    )


def _retrieval(evidence: list[Evidence] | None = None) -> RetrievalResponse:
    selected = tuple(evidence if evidence is not None else [_evidence()])
    return RetrievalResponse(
        original_query="synthetic question",
        normalized_query="synthetic question",
        configuration={"top_k": 5},
        evidence=selected,
        diagnostics={"returned_results": len(selected)},
        warnings=(),
    )


class FakeRetriever:
    def __init__(
        self,
        response: RetrievalResponse | None = None,
        error: Exception | None = None,
    ) -> None:
        self.response = response or _retrieval()
        self.error = error
        self.calls = []

    def retrieve(self, query, top_k=5, filters=None, score_threshold=None):
        self.calls.append(
            {
                "query": query,
                "top_k": top_k,
                "filters": filters,
                "score_threshold": score_threshold,
            }
        )
        if self.error is not None:
            raise self.error
        return self.response


class FakeLLM:
    def __init__(self, error: Exception | None = None) -> None:
        self.error = error
        self.messages = []
        self.languages = []

    def complete(self, messages):
        self.messages.append(messages)
        payload = json.loads(messages[-1]["content"])
        self.languages.append(payload["answer_language"])
        if self.error is not None:
            raise self.error
        return ChatCompletion(
            content=json.dumps(
                {
                    "answer": "A synthetic answer supported by [E1].",
                    "citation_ids": ["E1"],
                    "uncertainty_notes": [],
                    "conflicting_accounts": [],
                }
            ),
            model="synthetic-api-model",
            usage={"total_tokens": 3},
        )


def _build_client(
    *,
    evidence: list[Evidence] | None = None,
    retrieval_error: Exception | None = None,
    llm_error: Exception | None = None,
    settings: ApiSettings | None = None,
):
    retriever = FakeRetriever(
        response=_retrieval(evidence) if retrieval_error is None else None,
        error=retrieval_error,
    )
    llm = FakeLLM(error=llm_error)
    service = AnswerGenerationService(
        retriever=retriever,
        llm_client=llm,
        model_name="synthetic-api-model",
    )
    app = create_app(
        answer_generation_service=service,
        retrieval_health_check=lambda: True,
        settings=settings,
    )
    return TestClient(app), retriever, llm


class ApiHealthAndDocsTests(unittest.TestCase):
    def test_api_settings_default_to_english_and_reject_wildcard_cors(self):
        self.assertEqual(ApiSettings().default_language, "en")
        with self.assertRaisesRegex(ValueError, "explicit HTTP"):
            ApiSettings(cors_origins=("*",)).validate()

    def test_health_reports_status_without_exposing_credentials(self):
        with patch.dict(
            "os.environ",
            {
                "LLM_PROVIDER": "remote",
                "LLM_API_URL": "https://llm.example/v1",
                "LLM_API_KEY": "synthetic-secret-not-for-output",
                "LLM_MODEL": "synthetic-model",
            },
            clear=False,
        ):
            client, _, _ = _build_client()
            response = client.get("/health")
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["status"], "ok")
        self.assertTrue(response.json()["retrieval_service_available"])
        self.assertTrue(response.json()["llm_provider_configured"])
        self.assertNotIn("synthetic-secret-not-for-output", response.text)

    def test_health_shows_unconfigured_remote_provider_without_failing(self):
        with patch.dict(
            "os.environ",
            {"LLM_API_URL": "", "LLM_API_KEY": ""},
            clear=False,
        ):
            client, _, _ = _build_client()
            response = client.get("/health")
        self.assertEqual(response.status_code, 200)
        self.assertFalse(response.json()["llm_provider_configured"])

    def test_health_reports_missing_retrieval_index(self):
        app = create_app(
            answer_generation_service=object(),
            retrieval_health_check=lambda: False,
        )
        response = TestClient(app).get("/health")
        self.assertEqual(response.status_code, 200)
        self.assertFalse(response.json()["retrieval_service_available"])

    def test_openapi_swagger_and_redoc_are_available(self):
        client, _, _ = _build_client()
        self.assertEqual(client.get("/openapi.json").status_code, 200)
        self.assertEqual(client.get("/docs").status_code, 200)
        self.assertEqual(client.get("/redoc").status_code, 200)


class ChatEndpointTests(unittest.TestCase):
    def test_each_supported_language_reaches_answer_generation(self):
        client, retriever, llm = _build_client()
        for language in ("ar", "ary", "fr", "en"):
            with self.subTest(language=language):
                response = client.post(
                    "/api/v1/chat",
                    json={"question": "Synthetic test question?", "language": language},
                )
                self.assertEqual(response.status_code, 200)
                self.assertEqual(response.json()["language"], language)
                self.assertEqual(response.json()["status"], "answered")
        self.assertEqual(llm.languages, ["ar", "ary", "fr", "en"])
        self.assertEqual(len(retriever.calls), 4)

    def test_omitted_language_uses_documented_english_default(self):
        client, _, llm = _build_client()
        response = client.post(
            "/api/v1/chat",
            json={"question": "Synthetic test question?"},
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["language"], "en")
        self.assertEqual(llm.languages, ["en"])

    def test_unsupported_language_and_empty_question_are_rejected(self):
        client, _, _ = _build_client()
        unsupported = client.post(
            "/api/v1/chat",
            json={"question": "Question", "language": "de"},
        )
        empty = client.post(
            "/api/v1/chat",
            json={"question": " \n ", "language": "en"},
        )
        self.assertEqual(unsupported.status_code, 422)
        self.assertEqual(empty.status_code, 422)

    def test_top_k_is_bounded_and_unknown_fields_are_rejected(self):
        client, _, _ = _build_client()
        too_many = client.post(
            "/api/v1/chat",
            json={"question": "Question", "top_k": 21},
        )
        extra = client.post(
            "/api/v1/chat",
            json={"question": "Question", "unexpected": True},
        )
        self.assertEqual(too_many.status_code, 422)
        self.assertEqual(extra.status_code, 422)
        boolean_top_k = client.post(
            "/api/v1/chat",
            json={"question": "Question", "top_k": True},
        )
        self.assertEqual(boolean_top_k.status_code, 422)

    def test_empty_retrieval_returns_insufficient_evidence_without_llm_call(self):
        client, _, llm = _build_client(evidence=[])
        response = client.post(
            "/api/v1/chat",
            json={"question": "Synthetic question?", "language": "en"},
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["status"], "insufficient_evidence")
        self.assertEqual(response.json()["citations"], [])
        self.assertEqual(response.json()["retrieval"]["results_count"], 0)
        self.assertEqual(llm.messages, [])

    def test_weak_evidence_preserves_insufficient_evidence_behavior(self):
        weak = _evidence()
        weak = Evidence(
            **{
                **weak.to_dict(),
                "score": 0.1,
                "missing_provenance": [],
            }
        )
        client, _, llm = _build_client(evidence=[weak])
        response = client.post(
            "/api/v1/chat",
            json={"question": "Synthetic question?", "language": "en"},
        )
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["status"], "insufficient_evidence")
        self.assertEqual(llm.messages, [])

    def test_citations_preserve_source_chunk_location_quote_and_provenance(self):
        client, _, _ = _build_client()
        response = client.post(
            "/api/v1/chat",
            json={"question": "Synthetic question?", "language": "en"},
        )
        citation = response.json()["citations"][0]
        self.assertEqual(citation["source_id"], "synthetic-source-001")
        self.assertEqual(citation["document_id"], "synthetic-document-001")
        self.assertEqual(citation["chunk_id"], "synthetic-chunk-001")
        self.assertEqual(citation["page_start"], 12)
        self.assertEqual(citation["page_end"], 13)
        self.assertEqual(citation["quote"], _evidence().text)
        self.assertTrue(citation["provenance_complete"])
        self.assertEqual(response.json()["retrieval"]["results_count"], 1)

    def test_retrieval_failure_returns_503_with_safe_message(self):
        client, _, _ = _build_client(
            retrieval_error=RetrievalError("internal provider secret")
        )
        response = client.post(
            "/api/v1/chat",
            json={"question": "Synthetic question?", "language": "en"},
        )
        self.assertEqual(response.status_code, 503)
        self.assertNotIn("internal provider secret", response.text)
        self.assertIn("unavailable", response.json()["detail"])

    def test_unavailable_service_initialization_returns_503(self):
        def fail_initialization():
            raise ValueError("private initialization details")

        app = create_app(answer_service_factory=fail_initialization)
        response = TestClient(app).post(
            "/api/v1/chat",
            json={"question": "Synthetic question?", "language": "en"},
        )
        self.assertEqual(response.status_code, 503)
        self.assertNotIn("private initialization details", response.text)

    def test_llm_unavailable_returns_503_without_sensitive_error_details(self):
        client, _, _ = _build_client(
            llm_error=LLMClientError("synthetic-secret-not-for-output")
        )
        with self.assertLogs("backend.app.api.routes.chat", level="WARNING") as logs:
            response = client.post(
                "/api/v1/chat",
                json={"question": "Synthetic question?", "language": "en"},
            )
        self.assertEqual(response.status_code, 503)
        self.assertNotIn("synthetic-secret-not-for-output", response.text)
        self.assertNotIn("synthetic-secret-not-for-output", "\n".join(logs.output))

    def test_llm_timeout_returns_504(self):
        client, _, _ = _build_client(
            llm_error=LLMClientTimeoutError("synthetic timeout")
        )
        response = client.post(
            "/api/v1/chat",
            json={"question": "Synthetic question?", "language": "en"},
        )
        self.assertEqual(response.status_code, 504)
        self.assertNotIn("synthetic timeout", response.text)

    def test_overall_request_timeout_returns_504(self):
        class SlowService:
            def answer_question(self, question, *, top_k, language):
                time.sleep(0.2)
                raise RuntimeError("late result")

        app = create_app(
            answer_generation_service=SlowService(),
            retrieval_health_check=lambda: True,
            settings=ApiSettings(request_timeout_seconds=0.1),
        )
        response = TestClient(app).post(
            "/api/v1/chat",
            json={"question": "Synthetic question?", "language": "en"},
        )
        self.assertEqual(response.status_code, 504)
        self.assertNotIn("late result", response.text)

    def test_unexpected_error_is_generic_500(self):
        class BrokenService:
            def answer_question(self, question, *, top_k, language):
                raise LookupError("synthetic-private-detail")

        app = create_app(
            answer_generation_service=BrokenService(),
            retrieval_health_check=lambda: True,
        )
        response = TestClient(app).post(
            "/api/v1/chat",
            json={"question": "Synthetic question?", "language": "en"},
        )
        self.assertEqual(response.status_code, 500)
        self.assertNotIn("synthetic-private-detail", response.text)

    def test_request_body_size_limit(self):
        client, _, _ = _build_client(
            settings=ApiSettings(max_request_bytes=1024),
        )
        response = client.post(
            "/api/v1/chat",
            content=json.dumps({"question": "x" * 1400}),
            headers={"Content-Type": "application/json"},
        )
        self.assertEqual(response.status_code, 413)

    def test_cors_is_restricted_to_configured_origin(self):
        client, _, _ = _build_client(
            settings=ApiSettings(cors_origins=("https://allowed.example",)),
        )
        allowed = client.get(
            "/health",
            headers={"Origin": "https://allowed.example"},
        )
        denied = client.get(
            "/health",
            headers={"Origin": "https://other.example"},
        )
        self.assertEqual(
            allowed.headers.get("access-control-allow-origin"),
            "https://allowed.example",
        )
        self.assertNotIn("access-control-allow-origin", denied.headers)


class ConversationEndpointTests(unittest.TestCase):
    def test_conversation_id_history_and_delete_lifecycle(self):
        client, _, _ = _build_client()
        answer = client.post(
            "/api/v1/chat",
            json={"question": "Synthetic question?", "language": "fr"},
        )
        self.assertEqual(answer.status_code, 200)
        conversation_id = answer.json()["conversation_id"]
        history = client.get(f"/api/v1/conversations/{conversation_id}")
        self.assertEqual(history.status_code, 200)
        self.assertEqual(
            [message["role"] for message in history.json()["messages"]],
            ["user", "assistant"],
        )
        self.assertEqual(
            history.json()["messages"][1]["citations"][0]["source_id"],
            "synthetic-source-001",
        )
        deleted = client.delete(f"/api/v1/conversations/{conversation_id}")
        missing = client.get(f"/api/v1/conversations/{conversation_id}")
        self.assertEqual(deleted.status_code, 204)
        self.assertEqual(missing.status_code, 404)

    def test_existing_conversation_can_be_reused_but_unknown_ids_are_404(self):
        client, _, _ = _build_client()
        created = client.post(
            "/api/v1/chat",
            json={"question": "First synthetic question?", "language": "en"},
        )
        conversation_id = created.json()["conversation_id"]
        reused = client.post(
            "/api/v1/chat",
            json={
                "question": "Second synthetic question?",
                "language": "en",
                "conversation_id": conversation_id,
            },
        )
        unknown = client.post(
            "/api/v1/chat",
            json={
                "question": "Unknown conversation",
                "language": "en",
                "conversation_id": "does-not-exist",
            },
        )
        self.assertEqual(reused.status_code, 200)
        self.assertEqual(reused.json()["conversation_id"], conversation_id)
        self.assertEqual(unknown.status_code, 404)

    def test_unknown_conversation_delete_returns_404(self):
        client, _, _ = _build_client()
        response = client.delete("/api/v1/conversations/unknown-id")
        self.assertEqual(response.status_code, 404)


if __name__ == "__main__":
    unittest.main()
