"""Typed response models returned by the REST API."""

from __future__ import annotations

from datetime import datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

from backend.app.api.schemas.requests import LanguageCode
from backend.app.rag.answer_generation import AnswerResponse


class HealthResponse(BaseModel):
    status: Literal["ok"] = "ok"
    version: str
    retrieval_service_available: bool
    llm_provider_configured: bool


class CitationResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    evidence_id: str = Field(description="Evidence label used by the generated answer.")
    chunk_id: str = Field(description="Stable retrieved chunk identifier.")
    source_id: str = Field(description="Catalog source identifier.")
    document_id: str = Field(description="Ingested document identifier.")
    source_title: str = Field(description="Title copied from retrieved source metadata.")
    author: str = Field(description="Author value copied from retrieved metadata.")
    chapter: str = Field(description="Available chapter or section locator.")
    volume: int | str | None = Field(description="Volume when recorded; otherwise unknown.")
    page_start: int | str | None = Field(description="Start page when recorded.")
    page_end: int | str | None = Field(description="End page when recorded.")
    quote: str = Field(description="Retrieved evidence text; not a generated quotation.")
    source_type: str = Field(description="Catalog source classification.")
    reliability_status: str = Field(description="Recorded status, not an API judgment.")
    retrieval_score: float = Field(description="Original similarity score from retrieval.")
    provenance_complete: bool = Field(description="Whether required provenance is present.")
    missing_provenance: list[str] = Field(description="Provenance fields unavailable.")
    source_url: str | None = Field(default=None, description="Verified source page URL when provided by the retrieval provider.")


class RetrievalSummary(BaseModel):
    results_count: int
    warnings: list[str]


class ChatResponse(BaseModel):
    conversation_id: str
    answer: str
    language: LanguageCode
    status: Literal["answered", "insufficient_evidence"]
    citations: list[CitationResponse]
    retrieval: RetrievalSummary


class ConversationMessage(BaseModel):
    role: Literal["user", "assistant"]
    content: str
    language: LanguageCode
    citations: list[CitationResponse] = Field(default_factory=list)


class ConversationHistoryResponse(BaseModel):
    conversation_id: str
    created_at: datetime
    updated_at: datetime
    messages: list[ConversationMessage]


class ErrorResponse(BaseModel):
    detail: str


def answer_citations(answer: AnswerResponse) -> list[CitationResponse]:
    serialized = answer.to_dict()
    evidence_by_id = {
        item["evidence_id"]: item for item in serialized.get("evidence", [])
    }
    citations = []
    for citation in serialized.get("citations", []):
        evidence = evidence_by_id.get(citation["evidence_id"])
        if evidence is None:
            raise ValueError("answer citation has no matching retrieved evidence")
        citations.append(
            CitationResponse(
                evidence_id=citation["evidence_id"],
                chunk_id=citation["chunk_id"],
                source_id=citation["source_id"],
                document_id=citation["document_id"],
                source_title=citation["title"],
                author=citation["author"],
                chapter=citation["chapter"],
                volume=citation["volume"],
                page_start=citation["page_start"],
                page_end=citation["page_end"],
                quote=evidence["text"],
                source_type=citation["source_type"],
                reliability_status=citation["reliability_status"],
                retrieval_score=citation["retrieval_score"],
                provenance_complete=citation["provenance_complete"],
                missing_provenance=citation["missing_provenance"],
                source_url=citation.get("source_url"),
            )
        )
    return citations
