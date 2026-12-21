"""Provider metadata CRUD and write-only secret rotation REST routes."""

from __future__ import annotations

from fastapi import APIRouter, Depends, Request, Response

from app.api.dependencies import get_provider_service, require_principal, require_scope
from app.schemas.providers import (
    ModelInfoResponse,
    ProviderCreateRequest,
    ProviderResponse,
    ProviderSecretWriteRequest,
    ProviderTestRequest,
    ProviderTestResponse,
    ProviderUpdateRequest,
)
from app.services.principal import Principal

router = APIRouter(prefix="/providers", tags=["providers"])


@router.get("", response_model=list[ProviderResponse])
async def list_providers(
    request: Request,
    principal: Principal = Depends(require_principal),
    _: None = Depends(require_scope("providers:read")),
) -> list[ProviderResponse]:
    return get_provider_service(request).list_providers(principal)


@router.post("", response_model=ProviderResponse, status_code=201)
async def create_provider(
    request: Request,
    payload: ProviderCreateRequest,
    principal: Principal = Depends(require_principal),
    _: None = Depends(require_scope("providers:control")),
) -> ProviderResponse:
    return get_provider_service(request).create_provider(principal, payload)


@router.get("/{provider_id}", response_model=ProviderResponse)
async def get_provider(
    request: Request,
    provider_id: str,
    principal: Principal = Depends(require_principal),
    _: None = Depends(require_scope("providers:read")),
) -> ProviderResponse:
    return get_provider_service(request).get_provider(principal, provider_id)


@router.patch("/{provider_id}", response_model=ProviderResponse)
async def update_provider(
    request: Request,
    provider_id: str,
    payload: ProviderUpdateRequest,
    principal: Principal = Depends(require_principal),
    _: None = Depends(require_scope("providers:control")),
) -> ProviderResponse:
    return get_provider_service(request).update_provider(principal, provider_id, payload)


@router.delete("/{provider_id}", status_code=204)
async def delete_provider(
    request: Request,
    provider_id: str,
    principal: Principal = Depends(require_principal),
    _: None = Depends(require_scope("providers:control")),
) -> Response:
    get_provider_service(request).delete_provider(principal, provider_id)
    return Response(status_code=204)


@router.put("/{provider_id}/secret", response_model=ProviderResponse)
async def set_provider_secret(
    request: Request,
    provider_id: str,
    payload: ProviderSecretWriteRequest,
    principal: Principal = Depends(require_principal),
    _: None = Depends(require_scope("providers:control")),
) -> ProviderResponse:
    return get_provider_service(request).set_secret(principal, provider_id, payload)


@router.delete("/{provider_id}/secret", status_code=204)
async def delete_provider_secret(
    request: Request,
    provider_id: str,
    principal: Principal = Depends(require_principal),
    _: None = Depends(require_scope("providers:control")),
) -> Response:
    get_provider_service(request).delete_secret(principal, provider_id)
    return Response(status_code=204)


@router.post("/{provider_id}/test", response_model=ProviderTestResponse)
async def test_provider(
    request: Request,
    provider_id: str,
    payload: ProviderTestRequest | None = None,
    principal: Principal = Depends(require_principal),
    _: None = Depends(require_scope("providers:read")),
) -> ProviderTestResponse:
    return await get_provider_service(request).test_provider(
        principal,
        provider_id,
        verify_inference=bool(payload.verify_inference) if payload else False,
        model=payload.model if payload else None,
    )


@router.get("/{provider_id}/models", response_model=list[ModelInfoResponse])
async def list_provider_models(
    request: Request,
    provider_id: str,
    principal: Principal = Depends(require_principal),
    _: None = Depends(require_scope("providers:read")),
) -> list[ModelInfoResponse]:
    return await get_provider_service(request).list_models(principal, provider_id)
