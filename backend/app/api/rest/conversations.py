"""Agent chat REST routes."""

from __future__ import annotations

from fastapi import APIRouter, Depends, Request

from app.api.dependencies import get_conversation_service, require_principal, require_scope
from app.schemas.conversations import ConversationResponse
from app.services.principal import Principal

router = APIRouter(prefix="/agents", tags=["conversations"])


@router.get("/{agent_id}/conversations", response_model=list[ConversationResponse])
async def list_conversations(
    request: Request,
    agent_id: str,
    principal: Principal = Depends(require_principal),
    _: None = Depends(require_scope("agents:read")),
) -> list[ConversationResponse]:
    return get_conversation_service(request).list_conversations(principal, agent_id)


@router.post("/{agent_id}/conversations", response_model=ConversationResponse, status_code=201)
async def create_conversation(
    request: Request,
    agent_id: str,
    principal: Principal = Depends(require_principal),
    _: None = Depends(require_scope("runs:execute")),
) -> ConversationResponse:
    return get_conversation_service(request).create_conversation(principal, agent_id)
