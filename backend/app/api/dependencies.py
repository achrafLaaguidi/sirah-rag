"""Dependency injection and lazy construction of existing RAG services."""

from __future__ import annotations

from dataclasses import replace
import logging
from pathlib import Path

from fastapi import FastAPI, HTTPException, Request, status

from backend.app.core.settings import IngestionSettings
from backend.app.rag.answer_generation import AnswerGenerationService
from backend.app.rag.llm_client import RemoteLLMClient, RemoteLLMConfig
from backend.app.rag.retrieval import RetrievalService
from backend.app.rag.vector_store import QdrantVectorStore
from backend.app.services.embedding_service import BgeM3EmbeddingService


logger = logging.getLogger(__name__)


def get_answer_generation_service(request: Request) -> AnswerGenerationService:
    app = request.app
    service = app.state.answer_generation_service
    if service is not None:
        return service
    with app.state.service_lock:
        service = app.state.answer_generation_service
        if service is not None:
            return service
        try:
            service = app.state.answer_service_factory()
        except Exception as exc:
            logger.warning("Answer service initialization failed (%s)", type(exc).__name__)
            raise HTTPException(
                status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
                detail="Answer generation service is unavailable.",
            ) from None
        app.state.answer_generation_service = service
        return service


def retrieval_service_available(request: Request) -> bool:
    if request.app.state.retrieval_health_check is not None:
        try:
            return bool(request.app.state.retrieval_health_check())
        except Exception as exc:
            logger.warning("Retrieval health check failed (%s)", type(exc).__name__)
            return False
    if request.app.state.answer_generation_service is not None:
        return True

    try:
        settings = IngestionSettings.from_env()
        store = _make_vector_store(settings)
        if store.path is not None and not store.path.exists() and not store.url:
            return False
        return bool(store.inspect().get("exists"))
    except Exception as exc:
        logger.warning("Retrieval health check failed (%s)", type(exc).__name__)
        return False


def llm_provider_configured() -> bool:
    try:
        RemoteLLMConfig.from_env()
    except ValueError:
        return False
    return True


def build_answer_generation_service(application: FastAPI) -> AnswerGenerationService:
    settings = IngestionSettings.from_env()
    llm_config = RemoteLLMConfig.from_env()
    if llm_config.timeout > application.state.api_settings.request_timeout_seconds:
        llm_config = replace(
            llm_config,
            timeout=application.state.api_settings.request_timeout_seconds,
        )
    embedding_service = BgeM3EmbeddingService(
        model_name=settings.embedding_model,
        device=settings.embedding_device,
        batch_size=settings.embedding_batch_size,
    )
    vector_store = _make_vector_store(settings)
    retriever = RetrievalService(
        embedding_service=embedding_service,
        vector_store=vector_store,
        source_catalog_path=Path(settings.source_catalog_path),
    )
    return AnswerGenerationService(
        retriever=retriever,
        llm_client=RemoteLLMClient(llm_config),
        model_name=llm_config.model,
    )


def _make_vector_store(settings: IngestionSettings) -> QdrantVectorStore:
    return QdrantVectorStore(
        collection_name=settings.qdrant_collection,
        path=settings.qdrant_path,
        url=settings.qdrant_url,
        api_key=settings.qdrant_api_key,
        embedding_model=settings.embedding_model,
    )
