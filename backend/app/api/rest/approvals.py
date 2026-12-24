"""Answers to tool calls that wait for a person."""

from __future__ import annotations

from fastapi import APIRouter, Depends, Request

from app.api.dependencies import get_approval_service, require_principal, require_scope
from app.schemas.runs import ApprovalDecisionRequest, ApprovalResponse
from app.services.principal import Principal

router = APIRouter(prefix="/approvals", tags=["approvals"])


@router.get("", response_model=list[ApprovalResponse])
async def list_approvals(
    request: Request,
    principal: Principal = Depends(require_principal),
    _: None = Depends(require_scope("agents:read")),
) -> list[ApprovalResponse]:
    return get_approval_service(request).list_pending(principal)


@router.post("/{approval_id}", response_model=ApprovalResponse)
async def decide_approval(
    request: Request,
    approval_id: str,
    payload: ApprovalDecisionRequest,
    principal: Principal = Depends(require_principal),
    _: None = Depends(require_scope("approvals:decide")),
) -> ApprovalResponse:
    return get_approval_service(request).decide(principal, approval_id, payload.approve)
