"""In-memory conversation history endpoints."""

from fastapi import APIRouter, HTTPException, Request, Response, status

from backend.app.api.conversation_store import ConversationStore
from backend.app.api.schemas.responses import ConversationHistoryResponse


router = APIRouter(prefix="/api/v1/conversations", tags=["conversations"])


@router.get(
    "/{conversation_id}",
    response_model=ConversationHistoryResponse,
    summary="Get conversation history",
    responses={404: {"description": "Conversation ID is unknown."}},
)
def get_conversation(
    conversation_id: str,
    request: Request,
) -> ConversationHistoryResponse:
    conversations: ConversationStore = request.app.state.conversation_store
    conversation = conversations.get(conversation_id)
    if conversation is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Conversation not found.",
        )
    return conversation


@router.delete(
    "/{conversation_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    summary="Delete conversation history",
    responses={404: {"description": "Conversation ID is unknown."}},
)
def delete_conversation(conversation_id: str, request: Request) -> Response:
    conversations: ConversationStore = request.app.state.conversation_store
    if not conversations.delete(conversation_id):
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Conversation not found.",
        )
    return Response(status_code=status.HTTP_204_NO_CONTENT)
