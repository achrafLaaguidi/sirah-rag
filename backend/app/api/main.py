"""FastAPI application factory and OpenAPI documentation."""

from __future__ import annotations

from collections.abc import Callable
from threading import Lock
from typing import Any

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from backend.app.api.api_settings import APP_VERSION, ApiSettings
from backend.app.api.conversation_store import ConversationStore
from backend.app.api.dependencies import build_answer_generation_service
from backend.app.api.request_limits import RequestBodyLimitMiddleware
from backend.app.api.routes.chat import router as chat_router
from backend.app.api.routes.conversations import router as conversations_router
from backend.app.api.routes.health import router as health_router


def create_app(
    *,
    answer_generation_service: Any | None = None,
    answer_service_factory: Callable[[], Any] | None = None,
    conversation_store: ConversationStore | None = None,
    retrieval_health_check: Callable[[], bool] | None = None,
    settings: ApiSettings | None = None,
) -> FastAPI:
    api_settings = settings or ApiSettings.from_env()
    api_settings.validate()
    application = FastAPI(
        title="Seerah RAG API",
        description=(
            "A multilingual HTTP interface for traceable Seerah retrieval and "
            "evidence-grounded answer generation. Similarity and citation "
            "traceability do not establish historical authenticity."
        ),
        version=APP_VERSION,
        openapi_url="/openapi.json",
        docs_url="/docs",
        redoc_url="/redoc",
    )
    application.state.api_settings = api_settings
    application.state.answer_generation_service = answer_generation_service
    application.state.answer_service_factory = answer_service_factory
    application.state.service_lock = Lock()
    application.state.answer_request_lock = Lock()
    application.state.conversation_store = (
        conversation_store
        if conversation_store is not None
        else ConversationStore(
            max_conversations=api_settings.max_conversations,
            max_messages_per_conversation=(
                api_settings.max_messages_per_conversation
            ),
        )
    )
    application.state.retrieval_health_check = retrieval_health_check

    if answer_service_factory is None and answer_generation_service is None:
        application.state.answer_service_factory = lambda: build_answer_generation_service(
            application
        )

    application.add_middleware(
        RequestBodyLimitMiddleware,
        max_body_bytes=api_settings.max_request_bytes,
    )
    application.add_middleware(
        CORSMiddleware,
        allow_origins=list(api_settings.cors_origins),
        allow_credentials=False,
        allow_methods=["GET", "POST", "DELETE"],
        allow_headers=["Content-Type"],
    )
    application.include_router(health_router)
    application.include_router(chat_router)
    application.include_router(conversations_router)

    def close_retrieval_provider() -> None:
        provider = getattr(application.state, "retrieval_provider", None)
        close = getattr(provider, "close", None)
        if callable(close):
            close()

    application.add_event_handler("shutdown", close_retrieval_provider)
    return application


app = create_app()
