"""Validated API request models."""

from __future__ import annotations

import unicodedata
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator


LanguageCode = Literal["ar", "ary", "fr", "en"]


class ChatRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    question: str = Field(
        ...,
        min_length=1,
        max_length=4096,
        description="Question about the Seerah; leading and trailing spaces are allowed.",
        examples=["What were the main events of the Hijrah?"],
    )
    language: LanguageCode | None = Field(
        default=None,
        description="Answer language: Modern Standard Arabic, Moroccan Darija, French, or English.",
        examples=["en"],
    )
    conversation_id: str | None = Field(
        default=None,
        min_length=1,
        max_length=128,
        description="Existing in-memory conversation ID; omit to create a conversation.",
    )
    top_k: int = Field(
        default=5,
        ge=1,
        le=20,
        strict=True,
        description="Maximum evidence items.",
    )

    @field_validator("question")
    @classmethod
    def validate_question_text(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("question must not be empty")
        if any(
            unicodedata.category(char) == "Cc" and char not in "\t\n\r"
            for char in value
        ):
            raise ValueError("question contains unsupported control characters")
        return value

    @field_validator("conversation_id")
    @classmethod
    def validate_conversation_id(cls, value: str | None) -> str | None:
        if value is not None and not value.strip():
            raise ValueError("conversation_id must not be empty")
        return value
