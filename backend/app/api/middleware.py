"""Cross-cutting HTTP middleware (request correlation, body cap, and security headers)."""

from __future__ import annotations

import re
import uuid
from collections.abc import Awaitable, Callable

from fastapi import Request, Response
from fastapi.responses import JSONResponse
from starlette.middleware.base import BaseHTTPMiddleware

_REQUEST_ID_PATTERN = re.compile(r"^[A-Za-z0-9._-]{1,64}$")
MAX_REQUEST_BODY_BYTES = 2 * 1024 * 1024  # 2 MiB

SECURITY_HEADERS: dict[str, str] = {
    "X-Content-Type-Options": "nosniff",
    "X-Frame-Options": "DENY",
    "Referrer-Policy": "no-referrer",
    "Permissions-Policy": "camera=(), microphone=(), geolocation=()",
    "Content-Security-Policy": (
        "default-src 'self'; "
        "script-src 'self'; "
        "style-src 'self'; "
        "img-src 'self' data:; "
        "font-src 'self'; "
        "connect-src 'self' ws: wss:; "
        "object-src 'none'; "
        "base-uri 'self'; "
        "frame-ancestors 'none'"
    ),
}


def _apply_headers(request: Request, response: Response, request_id: str) -> None:
    response.headers["X-Request-Id"] = request_id
    for header, value in SECURITY_HEADERS.items():
        response.headers.setdefault(header, value)
    if request.url.path.startswith("/api/"):
        response.headers.setdefault("Cache-Control", "no-store")
    if request.url.scheme == "https":
        response.headers.setdefault(
            "Strict-Transport-Security", "max-age=31536000; includeSubDomains"
        )


def _payload_too_large_response(request: Request, request_id: str) -> JSONResponse:
    resp = JSONResponse(
        status_code=413,
        content={
            "error": {
                "code": "PAYLOAD_TOO_LARGE",
                "message": (
                    f"Request body exceeds maximum allowed size ({MAX_REQUEST_BODY_BYTES} bytes)."
                ),
                "details": {},
                "request_id": request_id,
            }
        },
    )
    _apply_headers(request, resp, request_id)
    return resp


class RequestContextMiddleware(BaseHTTPMiddleware):
    """Attach X-Request-Id, enforce body size cap, and set defensive security headers."""

    async def dispatch(
        self,
        request: Request,
        call_next: Callable[[Request], Awaitable[Response]],
    ) -> Response:
        incoming = request.headers.get("x-request-id", "").strip()
        request_id = incoming if _REQUEST_ID_PATTERN.match(incoming) else str(uuid.uuid4())
        request.state.request_id = request_id

        content_length = request.headers.get("content-length")
        if content_length is not None:
            try:
                if int(content_length) > MAX_REQUEST_BODY_BYTES:
                    return _payload_too_large_response(request, request_id)
            except ValueError:
                pass

        response = await call_next(request)
        _apply_headers(request, response, request_id)
        return response
