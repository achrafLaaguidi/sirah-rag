"""Tests for the default retrieval provider selection."""

from __future__ import annotations

import os
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from backend.app.api.dependencies import (
    build_answer_generation_service,
    retrieval_service_available,
)
from backend.app.rag.shamela_mcp import ShamelaMCPConfig


class DefaultRetrievalProviderTests(unittest.TestCase):
    def test_service_factory_defaults_to_shamela_without_loading_embeddings(self) -> None:
        application = SimpleNamespace(
            state=SimpleNamespace(
                api_settings=SimpleNamespace(request_timeout_seconds=210.0),
                retrieval_provider=None,
            )
        )
        environment = {
            "LLM_PROVIDER": "remote",
            "LLM_API_URL": "https://llm.example/v1",
            "LLM_API_KEY": "test-only-key",
        }

        with (
            patch.dict(os.environ, environment, clear=True),
            patch(
                "backend.app.api.dependencies.ShamelaMCPRetriever"
            ) as shamela_retriever,
            patch(
                "backend.app.api.dependencies.RemoteLLMClient"
            ) as remote_llm_client,
            patch(
                "backend.app.api.dependencies.BgeM3EmbeddingService"
            ) as bge_embedding_service,
            patch(
                "backend.app.api.dependencies._make_vector_store"
            ) as make_vector_store,
        ):
            service = build_answer_generation_service(application)

        shamela_retriever.assert_called_once()
        remote_llm_client.assert_called_once()
        bge_embedding_service.assert_not_called()
        make_vector_store.assert_not_called()
        self.assertIs(application.state.retrieval_provider, shamela_retriever.return_value)
        self.assertIs(service.retriever, shamela_retriever.return_value)

    def test_health_check_defaults_to_shamela(self) -> None:
        request = SimpleNamespace(
            app=SimpleNamespace(
                state=SimpleNamespace(
                    retrieval_health_check=None,
                    answer_generation_service=None,
                )
            )
        )
        with (
            patch.dict(os.environ, {}, clear=True),
            patch(
                "backend.app.api.dependencies.ShamelaMCPConfig.from_env",
                return_value=ShamelaMCPConfig(),
            ) as shamela_config,
        ):
            self.assertTrue(retrieval_service_available(request))

        shamela_config.assert_called_once_with()


if __name__ == "__main__":
    unittest.main()
