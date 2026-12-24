"""Agent chat REST routes."""

from __future__ import annotations

from fastapi import APIRouter, Depends, Request

from app.api.dependencies import get_conversation_service, require_principal, require_scope
from app.schemas.conversations import ConversationResponse, ConversationUpdateRequest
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


@router.patch("/{agent_id}/conversations/{conversation_id}", response_model=ConversationResponse)
async def rename_conversation(
    request: Request,
    agent_id: str,
    conversation_id: str,
    payload: ConversationUpdateRequest,
    principal: Principal = Depends(require_principal),
    _: None = Depends(require_scope("runs:execute")),
) -> ConversationResponse:
    return get_conversation_service(request).rename_conversation(
        principal, agent_id, conversation_id, payload
    )


@router.delete("/{agent_id}/conversations/{conversation_id}", status_code=204)
async def delete_conversation(
    request: Request,
    agent_id: str,
    conversation_id: str,
    principal: Principal = Depends(require_principal),
    _: None = Depends(require_scope("runs:execute")),
) -> None:
    get_conversation_service(request).delete_conversation(principal, agent_id, conversation_id)
