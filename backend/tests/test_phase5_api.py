from __future__ import annotations

import json
import sys
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from threading import Barrier, Event
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT))

from fastapi.testclient import TestClient

from backend.app.api.api_settings import ApiSettings
from backend.app.api.conversation_store import ConversationStore
from backend.app.api.main import create_app
from backend.app.api.schemas.responses import ChatResponse, RetrievalSummary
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
    conversation_store: ConversationStore | None = None,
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
        conversation_store=conversation_store,
    )
    return TestClient(app), retriever, llm


def _stored_response(
    conversation_id: str,
    answer: str = "Synthetic answer",
) -> ChatResponse:
    return ChatResponse(
        conversation_id=conversation_id,
        answer=answer,
        language="en",
        status="answered",
        citations=[],
        retrieval=RetrievalSummary(results_count=0, warnings=[]),
    )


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


class ConversationStoreTests(unittest.TestCase):
    def test_conversation_limit_uses_deterministic_lru_eviction(self):
        store = ConversationStore(
            max_conversations=3,
            max_messages_per_conversation=4,
        )
        for conversation_id in ("a", "b"):
            self.assertTrue(
                store.append_exchange(
                    conversation_id=conversation_id,
                    question=f"question-{conversation_id}",
                    response=_stored_response(conversation_id),
                )
            )
        self.assertEqual(len(store), 2)

        store.append_exchange(
            conversation_id="c",
            question="question-c",
            response=_stored_response("c"),
        )
        self.assertEqual(len(store), 3)
        store.get("a")
        store.append_exchange(
            conversation_id="d",
            question="question-d",
            response=_stored_response("d"),
        )

        self.assertEqual(len(store), 3)
        self.assertIsNone(store.get("b"))
        self.assertIsNotNone(store.get("a"))
        self.assertIsNotNone(store.get("c"))
        self.assertIsNotNone(store.get("d"))

    def test_message_limit_retains_latest_complete_exchanges(self):
        store = ConversationStore(
            max_conversations=2,
            max_messages_per_conversation=4,
        )
        for index in range(2):
            store.append_exchange(
                conversation_id="bounded",
                question=f"question-{index}",
                response=_stored_response("bounded", f"answer-{index}"),
            )
        at_limit = store.get("bounded")
        self.assertEqual(len(at_limit.messages), 4)

        store.append_exchange(
            conversation_id="bounded",
            question="question-2",
            response=_stored_response("bounded", "answer-2"),
        )
        beyond_limit = store.get("bounded")
        self.assertEqual(
            [(message.role, message.content) for message in beyond_limit.messages],
            [
                ("user", "question-1"),
                ("assistant", "answer-1"),
                ("user", "question-2"),
                ("assistant", "answer-2"),
            ],
        )

    def test_odd_message_limit_never_splits_an_exchange(self):
        store = ConversationStore(
            max_conversations=1,
            max_messages_per_conversation=3,
        )
        for index in range(3):
            store.append_exchange(
                conversation_id="odd-limit",
                question=f"question-{index}",
                response=_stored_response("odd-limit", f"answer-{index}"),
            )

        history = store.get("odd-limit")
        self.assertEqual(len(history.messages), 2)
        self.assertEqual(
            [(message.role, message.content) for message in history.messages],
            [("user", "question-2"), ("assistant", "answer-2")],
        )

    def test_invalid_store_limits_are_rejected(self):
        for options in (
            {"max_conversations": 0},
            {"max_messages_per_conversation": 1},
        ):
            with self.subTest(options=options), self.assertRaises(ValueError):
                ConversationStore(**options)

    def test_concurrent_creation_around_limit_keeps_bounded_valid_entries(self):
        worker_count = 32
        store = ConversationStore(
            max_conversations=8,
            max_messages_per_conversation=4,
        )
        barrier = Barrier(worker_count)

        def create(index: int) -> bool:
            barrier.wait(timeout=5)
            conversation_id = f"concurrent-{index}"
            return store.append_exchange(
                conversation_id=conversation_id,
                question=f"question-{index}",
                response=_stored_response(
                    conversation_id,
                    f"answer-{index}",
                ),
            )

        with ThreadPoolExecutor(max_workers=worker_count) as executor:
            results = list(executor.map(create, range(worker_count)))

        self.assertTrue(all(results))
        self.assertEqual(len(store), 8)
        histories = [
            store.get(f"concurrent-{index}")
            for index in range(worker_count)
        ]
        retained = [history for history in histories if history is not None]
        self.assertEqual(len(retained), 8)
        for history in retained:
            self.assertEqual(len(history.messages), 2)
            self.assertEqual(
                history.conversation_id,
                f"concurrent-{history.messages[0].content.removeprefix('question-')}",
            )

    def test_concurrent_message_appends_are_atomic_and_lossless(self):
        worker_count = 24
        store = ConversationStore(
            max_conversations=2,
            max_messages_per_conversation=(worker_count + 1) * 2,
        )
        store.append_exchange(
            conversation_id="shared",
            question="initial-question",
            response=_stored_response("shared", "initial-answer"),
        )
        barrier = Barrier(worker_count)

        def append(index: int) -> bool:
            barrier.wait(timeout=5)
            question = f"question-{index}"
            return store.append_exchange(
                conversation_id="shared",
                question=question,
                response=_stored_response("shared", f"answer:{question}"),
                create_if_missing=False,
            )

        with ThreadPoolExecutor(max_workers=worker_count) as executor:
            results = list(executor.map(append, range(worker_count)))

        history = store.get("shared")
        self.assertTrue(all(results))
        self.assertEqual(len(history.messages), 2 * (worker_count + 1))
        self.assertEqual(history.messages[0].content, "initial-question")
        for user_message, assistant_message in zip(
            history.messages[::2],
            history.messages[1::2],
        ):
            self.assertEqual(user_message.role, "user")
            self.assertEqual(assistant_message.role, "assistant")
            self.assertEqual(
                assistant_message.content,
                f"answer:{user_message.content}"
                if user_message.content != "initial-question"
                else "initial-answer",
            )
        self.assertEqual(
            {
                message.content
                for message in history.messages
                if message.role == "user"
            },
            {"initial-question"}
            | {f"question-{index}" for index in range(worker_count)},
        )

    def test_concurrent_access_to_different_conversations(self):
        worker_count = 16
        store = ConversationStore(
            max_conversations=worker_count,
            max_messages_per_conversation=4,
        )
        barrier = Barrier(worker_count)

        def operate(index: int) -> str:
            barrier.wait(timeout=5)
            conversation_id = f"different-{index}"
            store.append_exchange(
                conversation_id=conversation_id,
                question=f"question-{index}",
                response=_stored_response(conversation_id),
            )
            return conversation_id

        with ThreadPoolExecutor(max_workers=worker_count) as executor:
            ids = list(executor.map(operate, range(worker_count)))

        self.assertEqual(len(store), worker_count)
        self.assertEqual(
            {store.get(conversation_id).conversation_id for conversation_id in ids},
            set(ids),
        )

    def test_concurrent_delete_and_get_return_consistent_snapshot(self):
        store = ConversationStore()
        store.append_exchange(
            conversation_id="delete-race",
            question="question",
            response=_stored_response("delete-race"),
        )
        barrier = Barrier(2)

        def get_history():
            barrier.wait(timeout=5)
            return store.get("delete-race")

        def delete_history():
            barrier.wait(timeout=5)
            return store.delete("delete-race")

        with ThreadPoolExecutor(max_workers=2) as executor:
            get_future = executor.submit(get_history)
            delete_future = executor.submit(delete_history)
            snapshot = get_future.result(timeout=5)
            deleted = delete_future.result(timeout=5)

        self.assertTrue(deleted)
        self.assertIsNone(store.get("delete-race"))
        if snapshot is not None:
            self.assertEqual(
                [message.role for message in snapshot.messages],
                ["user", "assistant"],
            )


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

    def test_api_conversation_limits_apply_with_deterministic_lru_eviction(self):
        store = ConversationStore(
            max_conversations=2,
            max_messages_per_conversation=4,
        )
        client, _, _ = _build_client(conversation_store=store)
        created = []
        for question in ("first", "second"):
            response = client.post(
                "/api/v1/chat",
                json={"question": f"Synthetic {question} question?"},
            )
            self.assertEqual(response.status_code, 200)
            created.append(response.json()["conversation_id"])
        self.assertEqual(len(store), 2)

        self.assertEqual(
            client.get(f"/api/v1/conversations/{created[0]}").status_code,
            200,
        )
        third = client.post(
            "/api/v1/chat",
            json={"question": "Synthetic third question?"},
        )
        self.assertEqual(third.status_code, 200)
        self.assertEqual(
            client.get(f"/api/v1/conversations/{created[0]}").status_code,
            200,
        )
        self.assertEqual(
            client.get(f"/api/v1/conversations/{created[1]}").status_code,
            404,
        )
        self.assertEqual(
            client.get(
                f"/api/v1/conversations/{third.json()['conversation_id']}"
            ).status_code,
            200,
        )

    def test_api_message_limit_preserves_latest_user_assistant_pairs(self):
        store = ConversationStore(
            max_conversations=1,
            max_messages_per_conversation=4,
        )
        client, _, _ = _build_client(conversation_store=store)
        first = client.post(
            "/api/v1/chat",
            json={"question": "First synthetic question?"},
        )
        conversation_id = first.json()["conversation_id"]
        second = client.post(
            "/api/v1/chat",
            json={
                "question": "Second synthetic question?",
                "conversation_id": conversation_id,
            },
        )
        history_at_limit = client.get(
            f"/api/v1/conversations/{conversation_id}"
        )
        self.assertEqual(second.status_code, 200)
        self.assertEqual(len(history_at_limit.json()["messages"]), 4)

        third = client.post(
            "/api/v1/chat",
            json={
                "question": "Third synthetic question?",
                "conversation_id": conversation_id,
            },
        )
        history_beyond_limit = client.get(
            f"/api/v1/conversations/{conversation_id}"
        )
        self.assertEqual(third.status_code, 200)
        self.assertEqual(
            [message["role"] for message in history_beyond_limit.json()["messages"]],
            ["user", "assistant", "user", "assistant"],
        )
        self.assertEqual(
            history_beyond_limit.json()["messages"][-2]["content"],
            "Third synthetic question?",
        )

    def test_concurrent_api_chats_preserve_all_exchange_pairs(self):
        worker_count = 8
        store = ConversationStore(
            max_conversations=2,
            max_messages_per_conversation=(worker_count + 1) * 2,
        )
        client, _, _ = _build_client(conversation_store=store)
        first = client.post(
            "/api/v1/chat",
            json={"question": "Initial synthetic question?"},
        )
        conversation_id = first.json()["conversation_id"]
        barrier = Barrier(worker_count)

        def send_question(index: int):
            barrier.wait(timeout=5)
            return client.post(
                "/api/v1/chat",
                json={
                    "question": f"Concurrent question {index}?",
                    "conversation_id": conversation_id,
                },
            )

        with ThreadPoolExecutor(max_workers=worker_count) as executor:
            responses = list(executor.map(send_question, range(worker_count)))

        self.assertTrue(all(response.status_code == 200 for response in responses))
        history = client.get(
            f"/api/v1/conversations/{conversation_id}"
        ).json()
        messages = history["messages"]
        self.assertEqual(len(messages), 2 * (worker_count + 1))
        self.assertEqual(messages[0]["content"], "Initial synthetic question?")
        questions = {
            message["content"]
            for message in messages
            if message["role"] == "user"
        }
        self.assertEqual(
            questions,
            {"Initial synthetic question?"}
            | {
                f"Concurrent question {index}?"
                for index in range(worker_count)
            },
        )
        self.assertEqual(
            [message["role"] for message in messages],
            ["user", "assistant"] * (worker_count + 1),
        )

    def test_delete_racing_with_chat_does_not_resurrect_conversation(self):
        store = ConversationStore()
        store.append_exchange(
            conversation_id="delete-during-answer",
            question="initial question",
            response=_stored_response("delete-during-answer"),
        )
        client, _, _ = _build_client(conversation_store=store)
        service = client.app.state.answer_generation_service
        original_answer = service.answer_question
        answer_started = Event()
        continue_answer = Event()

        def blocked_answer(question, *, top_k, language):
            answer_started.set()
            if not continue_answer.wait(timeout=5):
                raise TimeoutError("test synchronization timed out")
            return original_answer(question, top_k=top_k, language=language)

        with (
            patch.object(service, "answer_question", side_effect=blocked_answer),
            ThreadPoolExecutor(max_workers=1) as executor,
        ):
            future = executor.submit(
                client.post,
                "/api/v1/chat",
                json={
                    "question": "Concurrent synthetic question?",
                    "conversation_id": "delete-during-answer",
                },
            )
            self.assertTrue(answer_started.wait(timeout=5))
            deleted = client.delete(
                "/api/v1/conversations/delete-during-answer"
            )
            continue_answer.set()
            response = future.result(timeout=5)

        self.assertEqual(deleted.status_code, 204)
        self.assertEqual(response.status_code, 404)
        self.assertEqual(response.json(), {"detail": "Conversation not found."})
        self.assertIsNone(store.get("delete-during-answer"))

    def test_unrelated_or_malformed_ids_do_not_access_or_delete_history(self):
        store = ConversationStore()
        store.append_exchange(
            conversation_id="owned-conversation",
            question="Synthetic private question?",
            response=_stored_response("owned-conversation"),
        )
        client, _, _ = _build_client(conversation_store=store)

        unknown = client.get("/api/v1/conversations/other-conversation")
        altered = client.get("/api/v1/conversations/owned-conversation%20")
        deletion = client.delete("/api/v1/conversations/other-conversation")
        malformed = client.post(
            "/api/v1/chat",
            json={
                "question": "Synthetic question?",
                "conversation_id": "   ",
            },
        )
        self.assertEqual(unknown.status_code, 404)
        self.assertEqual(altered.status_code, 404)
        self.assertEqual(deletion.status_code, 404)
        self.assertEqual(malformed.status_code, 422)
        self.assertIsNotNone(store.get("owned-conversation"))

    def test_conversation_limits_load_from_api_environment(self):
        with patch.dict(
            "os.environ",
            {
                "API_MAX_CONVERSATIONS": "7",
                "API_MAX_MESSAGES_PER_CONVERSATION": "12",
            },
        ):
            settings = ApiSettings.from_env()

        self.assertEqual(settings.max_conversations, 7)
        self.assertEqual(settings.max_messages_per_conversation, 12)
        app = create_app(settings=settings)
        self.assertEqual(
            app.state.conversation_store.max_conversations,
            7,
        )
        self.assertEqual(
            app.state.conversation_store.max_messages_per_conversation,
            12,
        )

    def test_invalid_conversation_limit_configuration_is_rejected(self):
        for options in (
            {"max_conversations": 0},
            {"max_messages_per_conversation": 1},
        ):
            with self.subTest(options=options), self.assertRaises(ValueError):
                ApiSettings(**options).validate()


if __name__ == "__main__":
    unittest.main()
