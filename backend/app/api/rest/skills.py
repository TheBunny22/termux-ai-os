"""REST routes for skill review, approval, and agent assignment."""

from __future__ import annotations

from fastapi import APIRouter, Depends, Request

from app.api.dependencies import get_skill_service, require_principal, require_scope
from app.schemas.skills import (
    AgentSkillsUpdateRequest,
    SkillApproveRequest,
    SkillDetailResponse,
    SkillResponse,
)
from app.services.principal import Principal

router = APIRouter(prefix="/skills", tags=["skills"])
agent_skills_router = APIRouter(prefix="/agents", tags=["skills"])


@router.get("", response_model=list[SkillResponse])
async def list_skills(
    request: Request,
    principal: Principal = Depends(require_principal),
    _: None = Depends(require_scope("tools:read")),
) -> list[SkillResponse]:
    return get_skill_service(request).list_skills(principal)


@router.post("/discover", response_model=list[SkillResponse])
async def discover_skills(
    request: Request,
    principal: Principal = Depends(require_principal),
    _: None = Depends(require_scope("tools:control")),
) -> list[SkillResponse]:
    return get_skill_service(request).discover(principal)


@router.get("/{skill_id}", response_model=SkillDetailResponse)
async def get_skill(
    request: Request,
    skill_id: str,
    principal: Principal = Depends(require_principal),
    _: None = Depends(require_scope("tools:read")),
) -> SkillDetailResponse:
    return get_skill_service(request).get_skill(principal, skill_id)


@router.post("/{skill_id}/enable", response_model=SkillResponse)
async def enable_skill(
    request: Request,
    skill_id: str,
    payload: SkillApproveRequest,
    principal: Principal = Depends(require_principal),
    _: None = Depends(require_scope("tools:control")),
) -> SkillResponse:
    return get_skill_service(request).approve(principal, skill_id, payload.content_hash)


@router.post("/{skill_id}/disable", response_model=SkillResponse)
async def disable_skill(
    request: Request,
    skill_id: str,
    principal: Principal = Depends(require_principal),
    _: None = Depends(require_scope("tools:control")),
) -> SkillResponse:
    return get_skill_service(request).disable(principal, skill_id)


@agent_skills_router.get("/{agent_id}/skills", response_model=list[SkillResponse])
async def list_agent_skills(
    request: Request,
    agent_id: str,
    principal: Principal = Depends(require_principal),
    _: None = Depends(require_scope("agents:read")),
) -> list[SkillResponse]:
    return get_skill_service(request).list_agent_skills(principal, agent_id)


@agent_skills_router.put("/{agent_id}/skills", response_model=list[SkillResponse])
async def set_agent_skills(
    request: Request,
    agent_id: str,
    payload: AgentSkillsUpdateRequest,
    principal: Principal = Depends(require_principal),
    _: None = Depends(require_scope("agents:control")),
) -> list[SkillResponse]:
    return get_skill_service(request).set_agent_skills(principal, agent_id, payload.skill_ids)
