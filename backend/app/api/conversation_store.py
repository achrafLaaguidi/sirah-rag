"""Bounded in-memory conversation history for a single API process."""

from __future__ import annotations

from collections import OrderedDict
from datetime import UTC, datetime
from threading import RLock

from backend.app.api.schemas.responses import (
    ChatResponse,
    ConversationHistoryResponse,
    ConversationMessage,
)


class ConversationStore:
    def __init__(
        self,
        *,
        max_conversations: int = 1000,
        max_messages_per_conversation: int = 100,
    ) -> None:
        if max_conversations < 1 or max_messages_per_conversation < 2:
            raise ValueError("conversation store limits must be positive")
        self.max_conversations = max_conversations
        self.max_messages_per_conversation = max_messages_per_conversation
        self._conversations: OrderedDict[str, ConversationHistoryResponse] = OrderedDict()
        self._lock = RLock()

    def contains(self, conversation_id: str) -> bool:
        with self._lock:
            return conversation_id in self._conversations

    def append_exchange(
        self,
        *,
        conversation_id: str,
        question: str,
        response: ChatResponse,
        create_if_missing: bool = True,
    ) -> bool:
        with self._lock:
            now = datetime.now(UTC)
            conversation = self._conversations.get(conversation_id)
            if conversation is None:
                if not create_if_missing:
                    return False
                conversation = ConversationHistoryResponse(
                    conversation_id=conversation_id,
                    created_at=now,
                    updated_at=now,
                    messages=[],
                )
            conversation.messages.extend(
                [
                    ConversationMessage(
                        role="user",
                        content=question,
                        language=response.language,
                    ),
                    ConversationMessage(
                        role="assistant",
                        content=response.answer,
                        language=response.language,
                        citations=response.citations,
                    ),
                ]
            )
            if len(conversation.messages) > self.max_messages_per_conversation:
                retained_message_count = (
                    self.max_messages_per_conversation
                    - self.max_messages_per_conversation % 2
                )
                conversation.messages = conversation.messages[
                    -retained_message_count:
                ]
            conversation.updated_at = now
            self._conversations[conversation_id] = conversation
            self._conversations.move_to_end(conversation_id)
            while len(self._conversations) > self.max_conversations:
                self._conversations.popitem(last=False)
            return True

    def get(self, conversation_id: str) -> ConversationHistoryResponse | None:
        with self._lock:
            conversation = self._conversations.get(conversation_id)
            if conversation is None:
                return None
            self._conversations.move_to_end(conversation_id)
            return conversation.model_copy(deep=True)

    def delete(self, conversation_id: str) -> bool:
        with self._lock:
            return self._conversations.pop(conversation_id, None) is not None

    def __len__(self) -> int:
        with self._lock:
            return len(self._conversations)
