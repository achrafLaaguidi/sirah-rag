"""Grounded question-answering endpoint."""

from __future__ import annotations

import asyncio
import logging
from threading import Lock
from time import monotonic
from uuid import uuid4

from fastapi import APIRouter, Depends, HTTPException, Request, status

from backend.app.api.conversation_store import ConversationStore
from backend.app.api.dependencies import get_answer_generation_service
from backend.app.api.schemas.requests import ChatRequest
from backend.app.api.schemas.responses import (
    ChatResponse,
    RetrievalSummary,
    answer_citations,
)
from backend.app.rag.answer_generation import AnswerGenerationError, AnswerGenerationService
from backend.app.rag.llm_client import LLMClientError, LLMClientTimeoutError
from backend.app.rag.retrieval import RetrievalError


logger = logging.getLogger(__name__)
router = APIRouter(prefix="/api/v1", tags=["chat"])


@router.post(
    "/chat",
    response_model=ChatResponse,
    summary="Ask a grounded Seerah question",
    description=(
        "Retrieves evidence and calls the existing grounded answer service. "
        "Supported language codes are ar, ary, fr, and en; omitted language uses "
        "the configured API default (English by default). Insufficient evidence "
        "is returned explicitly without an unsupported answer."
    ),
    responses={
        404: {"description": "Conversation ID is unknown."},
        413: {"description": "Request body exceeds the configured size limit."},
        422: {"description": "Invalid question, language, or top_k."},
        500: {"description": "Unexpected internal error."},
        502: {"description": "Remote model response failed grounding validation."},
        503: {"description": "Retrieval or answer-generation service unavailable."},
        504: {"description": "The configured request timeout was exceeded."},
    },
)
async def chat(
    payload: ChatRequest,
    request: Request,
    service: AnswerGenerationService = Depends(get_answer_generation_service),
) -> ChatResponse:
    conversations: ConversationStore = request.app.state.conversation_store
    is_new_conversation = payload.conversation_id is None
    conversation_id = payload.conversation_id or str(uuid4())
    if payload.conversation_id and not conversations.contains(conversation_id):
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Conversation not found.",
        )
    language = payload.language or request.app.state.api_settings.default_language
    logger.info(
        "checkpoint=chat_api stage=request_received status=completed language=%s top_k=%s question_chars=%s",
        language,
        payload.top_k,
        len(payload.question),
    )

    timeout = request.app.state.api_settings.request_timeout_seconds
    deadline = monotonic() + timeout

    def run_answer():
        lock: Lock = request.app.state.answer_request_lock
        # Do not run a queued request whose client has already received a 504.
        logger.info("checkpoint=chat_api stage=answer_lock status=waiting")
        if not lock.acquire(timeout=max(0.0, deadline - monotonic())):
            logger.warning("checkpoint=chat_api stage=answer_lock status=timeout")
            raise TimeoutError
        try:
            logger.info("checkpoint=chat_api stage=answer_lock status=acquired")
            if monotonic() >= deadline:
                logger.warning("checkpoint=chat_api stage=answer_execution status=skipped reason=deadline_expired")
                raise TimeoutError
            logger.info("checkpoint=chat_api stage=answer_execution status=started")
            answer = service.answer_question(
                payload.question,
                top_k=payload.top_k,
                language=language,
            )
            logger.info("checkpoint=chat_api stage=answer_execution status=completed")
            return answer
        finally:
            lock.release()

    try:
        answer = await asyncio.wait_for(
            asyncio.to_thread(run_answer),
            timeout=timeout,
        )
    except (TimeoutError, LLMClientTimeoutError):
        raise HTTPException(
            status_code=status.HTTP_504_GATEWAY_TIMEOUT,
            detail="The answer request timed out.",
        ) from None
    except LLMClientError as exc:
        logger.warning("Remote answer provider failed (%s)", type(exc).__name__)
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Answer generation service is unavailable.",
        ) from None
    except AnswerGenerationError as exc:
        logger.warning("Remote answer response was rejected (%s)", type(exc).__name__)
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail="Answer generation returned an invalid response.",
        ) from None
    except (RetrievalError, RuntimeError) as exc:
        logger.warning("RAG service failed (%s)", type(exc).__name__)
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Retrieval or answer generation service is unavailable.",
        ) from None
    except ValueError:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_ENTITY,
            detail="The question or answer options are invalid.",
        ) from None
    except Exception as exc:
        logger.error("Unexpected chat failure (%s)", type(exc).__name__)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="An internal error occurred.",
        ) from None

    try:
        citations = answer_citations(answer)
        response = ChatResponse(
            conversation_id=conversation_id,
            answer=answer.answer,
            language=language,
            status="answered" if answer.evidence_sufficient else "insufficient_evidence",
            citations=citations,
            retrieval=RetrievalSummary(
                results_count=len(answer.evidence),
                warnings=list(answer.retrieval_warnings),
            ),
        )
        stored = conversations.append_exchange(
            conversation_id=conversation_id,
            question=payload.question,
            response=response,
            create_if_missing=is_new_conversation,
        )
        if not stored:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Conversation not found.",
            )
        logger.info(
            "checkpoint=chat_api stage=response_built status=completed citations=%s evidence_count=%s answer_chars=%s",
            len(citations),
            len(answer.evidence),
            len(answer.answer),
        )
        return response
    except HTTPException:
        raise
    except Exception as exc:
        logger.error("Unexpected chat response failure (%s)", type(exc).__name__)
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="An internal error occurred.",
        ) from None
