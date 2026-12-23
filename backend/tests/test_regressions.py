"""Regression tests for runtime failures found in review."""

import http.client
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import httpx
from fastapi.testclient import TestClient

from backend.app.api.api_settings import ApiSettings
from backend.app.api.main import create_app
from backend.app.rag.answer_generation import _parse_model_answer
from backend.app.rag.llm_client import LLMClientError, RemoteLLMClient, RemoteLLMConfig
from backend.app.rag.retrieval import RetrievalError, RetrievalService
from backend.app.rag.shamela_mcp import ShamelaMCPClient, ShamelaMCPConfig, _sse_message
from backend.app.rag.vector_store import QdrantVectorStore


class RegressionTests(unittest.TestCase):
    def test_answer_service_factory_logs_exact_initialization_stage(self):
        from types import SimpleNamespace
        from backend.app.api.dependencies import build_answer_generation_service

        application = SimpleNamespace(
            state=SimpleNamespace(
                api_settings=SimpleNamespace(request_timeout_seconds=180.0),
                retrieval_provider=None,
            )
        )
        environment = {
            "RETRIEVAL_PROVIDER": "shamela",
            "LLM_PROVIDER": "remote",
            "LLM_API_URL": "not-a-valid-url",
            "LLM_API_KEY": "test-only-key",
            "LLM_MODEL": "test-model",
        }
        with patch.dict("os.environ", environment, clear=True):
            with self.assertLogs("backend.app.api.dependencies", level="ERROR") as captured:
                with self.assertRaises(ValueError):
                    build_answer_generation_service(application)

        self.assertTrue(
            any("stage=load_llm_config" in message for message in captured.output),
            captured.output,
        )
        self.assertTrue(
            any("exception_type=ValueError" in message for message in captured.output),
            captured.output,
        )
        self.assertFalse(any("test-only-key" in message for message in captured.output))

    def test_shamela_session_is_renewed_after_expiry(self):
        session = {"id": "first"}

        def handler(request):
            body = json.loads(request.content)
            method = body["method"]
            if method == "initialize":
                return httpx.Response(
                    200, json={"jsonrpc": "2.0", "id": body["id"], "result": {}},
                    headers={"Mcp-Session-Id": session["id"]},
                )
            if request.headers.get("Mcp-Session-Id") != session["id"]:
                return httpx.Response(404)
            if method.startswith("notifications/"):
                return httpx.Response(202)
            result = {"tools": [{"name": "t", "inputSchema": {"properties": {}}}]}
            return httpx.Response(200, json={"jsonrpc": "2.0", "id": body["id"], "result": result})

        client = ShamelaMCPClient(
            ShamelaMCPConfig(), http_client=httpx.Client(transport=httpx.MockTransport(handler))
        )
        client.call_tool("t", {})
        session["id"] = "second"
        client.call_tool("t", {})
        self.assertEqual(client._session_id, "second")

    def test_sse_picks_the_response_and_joins_data_lines(self):
        body = 'data: {"id": 1,\r\ndata: "result": {}}\r\n\r\ndata: {"method": "note"}\r\n\r\n'
        self.assertEqual(_sse_message(body, 1), {"id": 1, "result": {}})

    def test_fenced_model_json_is_accepted(self):
        content = json.dumps({
            "answer": "x [E1]", "citation_ids": ["E1"],
            "uncertainty_notes": [], "conflicting_accounts": [],
        })
        self.assertEqual(_parse_model_answer(f"```json\n{content}\n```", {"E1"})[0], "x [E1]")

    def test_truncated_llm_response_is_a_client_error(self):
        config = RemoteLLMConfig("http://example.invalid/v1", "k", "m", max_retries=0)
        with patch(
            "backend.app.rag.llm_client.urlopen", side_effect=http.client.IncompleteRead(b"")
        ):
            with self.assertRaises(LLMClientError):
                RemoteLLMClient(config).complete([{"role": "user", "content": "q"}])

    def test_vector_size_mismatch_is_a_retrieval_error(self):
        class Embeddings:
            def embed(self, texts):
                return [[1.0, 0.0, 0.0] for _ in texts]

        with tempfile.TemporaryDirectory() as directory:
            store = QdrantVectorStore(path=Path(directory) / "v")
            store.initialize(4)
            service = RetrievalService(
                embedding_service=Embeddings(), vector_store=store, source_catalog={}
            )
            with self.assertRaises(RetrievalError):
                service.retrieve("q")
            store.close()

    def test_request_that_cannot_start_in_time_never_runs(self):
        class Service:
            calls = 0

            def answer_question(self, *args, **kwargs):
                self.calls += 1

        service = Service()
        app = create_app(
            answer_generation_service=service,
            settings=ApiSettings(request_timeout_seconds=0.2),
        )
        app.state.answer_request_lock.acquire()
        with TestClient(app) as client:
            response = client.post("/api/v1/chat", json={"question": "q"})
        app.state.answer_request_lock.release()
        self.assertEqual(response.status_code, 504)
        self.assertEqual(service.calls, 0)


if __name__ == "__main__":
    unittest.main()
