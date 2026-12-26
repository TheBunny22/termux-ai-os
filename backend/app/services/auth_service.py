"""Authentication, session management, lockout, CSRF, and API token service."""

from __future__ import annotations

import hmac
import json
import logging
import sqlite3
import time
from collections import defaultdict, deque
from collections.abc import Callable
from dataclasses import replace
from datetime import UTC, datetime, timedelta

from app.config import Settings
from app.db.repositories.auth import AuthRepository
from app.db.repositories.system import SystemRepository
from app.domain.enums import UserRole
from app.domain.errors import conflict, forbidden, not_found, rate_limited, unauthenticated
from app.schemas.auth import (
    ApiTokenResponse,
    ChangePasswordRequest,
    CreateApiTokenRequest,
    CreatedApiTokenResponse,
    LoginRequest,
    SessionSummary,
    SetupRequest,
    UserResponse,
)
from app.security.passwords import hash_password, verify_password
from app.security.rbac import DOCUMENTED_TOKEN_SCOPES, has_scope, require_role
from app.security.tokens import (
    generate_api_token,
    generate_bootstrap_token,
    generate_csrf_token,
    generate_session_token,
    hash_token,
)
from app.services.principal import Principal

logger = logging.getLogger(__name__)

_DUMMY_PASSWORD_HASH = hash_password("dummy-timing-equalizer-password")
_LOGIN_IP_WINDOW_SEC = 60.0
_LOGIN_IP_MAX_ATTEMPTS = 15


def _iso_after(**kwargs: int) -> str:
    return (datetime.now(UTC) + timedelta(**kwargs)).strftime("%Y-%m-%dT%H:%M:%S.%f")[:-3] + "Z"


def _parse_iso(value: str) -> datetime:
    return datetime.fromisoformat(value.replace("Z", "+00:00"))


def _user_from_row(row: sqlite3.Row) -> UserResponse:
    return UserResponse(
        id=str(row["id"]),
        username=str(row["username"]),
        role=UserRole(str(row["role"])),
        is_active=bool(row["is_active"]),
        last_login_at=str(row["last_login_at"]) if row["last_login_at"] else None,
        created_at=str(row["created_at"]),
    )


def _token_from_row(row: sqlite3.Row) -> ApiTokenResponse:
    return ApiTokenResponse(
        id=str(row["id"]),
        name=str(row["name"]),
        token_prefix=str(row["token_prefix"]),
        scopes=list(json.loads(str(row["scopes_json"]))),
        expires_at=str(row["expires_at"]) if row["expires_at"] else None,
        last_used_at=str(row["last_used_at"]) if row["last_used_at"] else None,
        revoked_at=str(row["revoked_at"]) if row["revoked_at"] else None,
        created_at=str(row["created_at"]),
    )


class AuthService:
    def __init__(
        self,
        settings: Settings,
        auth_repo: AuthRepository,
        system_repo: SystemRepository,
        *,
        on_revoke_session: Callable[[str], None] | None = None,
        on_revoke_token: Callable[[str], None] | None = None,
        on_revoke_user_other_sessions: Callable[[str, str | None], None] | None = None,
    ) -> None:
        self._settings = settings
        self._auth = auth_repo
        self._system = system_repo
        self._on_revoke_session = on_revoke_session
        self._on_revoke_token = on_revoke_token
        self._on_revoke_user_other_sessions = on_revoke_user_other_sessions
        self._ip_failures: dict[str, deque[float]] = defaultdict(deque)
        self._bootstrap_token: str | None = None
        if self._auth.count_users() == 0:
            self._bootstrap_token = settings.bootstrap_token or generate_bootstrap_token()

    def _check_ip_rate_limit(self, ip_address: str | None) -> None:
        key = ip_address or "unknown"
        now = time.monotonic()
        bucket = self._ip_failures[key]
        while bucket and now - bucket[0] > _LOGIN_IP_WINDOW_SEC:
            bucket.popleft()
        if len(bucket) >= _LOGIN_IP_MAX_ATTEMPTS:
            raise rate_limited("Too many login attempts from this address. Try again shortly.")

    def _record_ip_failure(self, ip_address: str | None) -> None:
        key = ip_address or "unknown"
        now = time.monotonic()
        bucket = self._ip_failures[key]
        while bucket and now - bucket[0] > _LOGIN_IP_WINDOW_SEC:
            bucket.popleft()
        bucket.append(now)

    def is_principal_still_active(self, principal: Principal) -> bool:
        """Verify session/token backing a short-lived WS ticket has not been revoked."""
        if principal.session_id:
            row = self._auth.get_session_by_id(principal.session_id)
            if not row or row["revoked_at"] is not None or not bool(row["is_active"]):
                return False
            return _parse_iso(str(row["expires_at"])) > datetime.now(UTC)
        if principal.token_id:
            row = self._auth.get_api_token_by_id(principal.token_id)
            if not row or row["revoked_at"] is not None or not bool(row["is_active"]):
                return False
            return not (
                row["expires_at"] and _parse_iso(str(row["expires_at"])) <= datetime.now(UTC)
            )
        return True

    def refresh_principal(self, principal: Principal) -> Principal | None:
        """The same caller with the role they have now, or None once they are signed out."""
        user = self._auth.get_user_by_id(principal.user_id)
        if user is None or not self.is_principal_still_active(principal):
            return None
        return replace(principal, role=UserRole(str(user["role"])))

    @property
    def _session_idle_minutes(self) -> int:
        """Read ``session_idle_minutes`` from the persisted system settings,
        falling back to the env-based Settings default."""
        all_settings = self._system.get_all_settings()
        if "session_idle_minutes" in all_settings:
            return int(all_settings["session_idle_minutes"])
        return self._settings.session_idle_minutes

    @property
    def bootstrap_token(self) -> str | None:
        return self._bootstrap_token

    def needs_setup(self) -> bool:
        return self._auth.count_users() == 0

    def setup_initial_admin(
        self,
        payload: SetupRequest,
        *,
        ip_address: str | None,
        request_id: str | None,
    ) -> UserResponse:
        if not self.needs_setup():
            raise conflict("Initial setup has already been completed.")
        expected = self._bootstrap_token
        if not expected or not hmac.compare_digest(payload.bootstrap_token.strip(), expected):
            self._system.append_audit(
                actor_type="system",
                actor_id=None,
                action="auth.setup_denied",
                target_type="user",
                target_id=payload.username,
                outcome="denied",
                request_id=request_id,
                ip_address=ip_address,
            )
            raise forbidden("Invalid bootstrap token.")

        pw_hash = hash_password(payload.password)
        user_row = self._auth.create_user(payload.username, pw_hash, UserRole.ADMIN)
        self._bootstrap_token = None
        user = _user_from_row(user_row)
        self._system.append_audit(
            actor_type="user",
            actor_id=user.id,
            action="auth.setup_completed",
            target_type="user",
            target_id=user.id,
            outcome="success",
            request_id=request_id,
            ip_address=ip_address,
        )
        return user

    def login(
        self,
        payload: LoginRequest,
        *,
        user_agent: str | None,
        ip_address: str | None,
        request_id: str | None,
    ) -> tuple[UserResponse, str, str, str]:
        """Return ``(user, raw_session_token, raw_csrf_token, expires_at)``."""
        self._check_ip_rate_limit(ip_address)
        row = self._auth.get_user_by_username(payload.username)
        if not row or not bool(row["is_active"]):
            # Equalize scrypt latency for unknown/disabled accounts.
            verify_password(payload.password, _DUMMY_PASSWORD_HASH)
            self._record_ip_failure(ip_address)
            self._system.append_audit(
                actor_type="system",
                actor_id=None,
                action="auth.login_failed",
                target_type="user",
                target_id=payload.username.lower(),
                outcome="denied",
                request_id=request_id,
                ip_address=ip_address,
            )
            raise unauthenticated("Invalid credentials.")

        locked_until = row["locked_until"]
        if locked_until and _parse_iso(str(locked_until)) > datetime.now(UTC):
            raise rate_limited("Account temporarily locked due to repeated failed logins.")

        user_id = str(row["id"])
        if not verify_password(payload.password, str(row["password_hash"])):
            self._record_ip_failure(ip_address)
            failures = int(row["failed_login_count"]) + 1
            lock_iso: str | None = None
            if failures >= self._settings.login_max_attempts:
                lock_seconds = min(
                    900, 60 * (2 ** min(4, failures - self._settings.login_max_attempts))
                )
                lock_iso = _iso_after(seconds=lock_seconds)
            self._auth.record_login_failure(user_id, failures, lock_iso)
            self._system.append_audit(
                actor_type="user",
                actor_id=user_id,
                action="auth.login_failed",
                target_type="user",
                target_id=user_id,
                outcome="denied",
                request_id=request_id,
                ip_address=ip_address,
            )
            raise unauthenticated("Invalid credentials.")

        self._auth.record_login_success(user_id)
        raw_session = generate_session_token()
        raw_csrf = generate_csrf_token()
        expires_at = _iso_after(hours=self._settings.session_ttl_hours)

        self._auth.create_session(
            user_id=user_id,
            token_hash=hash_token(raw_session),
            csrf_token_hash=hash_token(raw_csrf),
            expires_at=expires_at,
            user_agent=user_agent,
            ip_address=ip_address,
        )
        updated_row = self._auth.get_user_by_id(user_id)
        assert updated_row is not None
        user = _user_from_row(updated_row)
        self._system.append_audit(
            actor_type="user",
            actor_id=user.id,
            action="auth.login_succeeded",
            target_type="user",
            target_id=user.id,
            outcome="success",
            request_id=request_id,
            ip_address=ip_address,
        )
        return user, raw_session, raw_csrf, expires_at

    def authenticate_session(
        self,
        raw_session_token: str,
        *,
        ip_address: str | None,
        request_id: str | None,
    ) -> Principal:
        row = self._auth.get_session_by_token_hash(hash_token(raw_session_token))
        if not row or row["revoked_at"] is not None or not bool(row["is_active"]):
            raise unauthenticated("Session is invalid or revoked.")
        now = datetime.now(UTC)
        if _parse_iso(str(row["expires_at"])) <= now:
            raise unauthenticated("Session has expired.")
        idle_limit = timedelta(minutes=self._session_idle_minutes)
        if now - _parse_iso(str(row["last_seen_at"])) > idle_limit:
            self._auth.revoke_session(str(row["id"]))
            raise unauthenticated("Session expired due to inactivity.")
        self._auth.touch_session(str(row["id"]))
        return Principal(
            user_id=str(row["user_id"]),
            username=str(row["username"]),
            role=UserRole(str(row["role"])),
            auth_type="session",
            session_id=str(row["id"]),
            csrf_token_hash=str(row["csrf_token_hash"]),
            ip_address=ip_address,
            request_id=request_id,
        )

    def authenticate_api_token(
        self,
        raw_token: str,
        *,
        ip_address: str | None,
        request_id: str | None,
    ) -> Principal:
        row = self._auth.get_api_token_by_hash(hash_token(raw_token))
        if not row or row["revoked_at"] is not None or not bool(row["is_active"]):
            raise unauthenticated("API token is invalid or revoked.")
        if row["expires_at"] and _parse_iso(str(row["expires_at"])) <= datetime.now(UTC):
            raise unauthenticated("API token has expired.")
        self._auth.touch_api_token(str(row["id"]))
        return Principal(
            user_id=str(row["user_id"]),
            username=str(row["username"]),
            role=UserRole(str(row["role"])),
            auth_type="api_token",
            token_id=str(row["id"]),
            scopes=list(json.loads(str(row["scopes_json"]))),
            ip_address=ip_address,
            request_id=request_id,
        )

    def logout(self, principal: Principal) -> None:
        if principal.session_id:
            self._auth.revoke_session(principal.session_id)
            if self._on_revoke_session is not None:
                self._on_revoke_session(principal.session_id)
            self._system.append_audit(
                actor_type="user",
                actor_id=principal.user_id,
                action="auth.logout",
                target_type="session",
                target_id=principal.session_id,
                outcome="success",
                request_id=principal.request_id,
                ip_address=principal.ip_address,
            )

    def get_user(self, user_id: str) -> UserResponse:
        row = self._auth.get_user_by_id(user_id)
        if not row:
            raise not_found("User not found.")
        return _user_from_row(row)

    def change_password(self, principal: Principal, payload: ChangePasswordRequest) -> None:
        row = self._auth.get_user_by_id(principal.user_id)
        if not row or not verify_password(payload.current_password, str(row["password_hash"])):
            raise unauthenticated("Current password is incorrect.")
        self._auth.update_password(principal.user_id, hash_password(payload.new_password))
        self._auth.revoke_other_sessions(principal.user_id, principal.session_id)
        if self._on_revoke_user_other_sessions is not None:
            self._on_revoke_user_other_sessions(principal.user_id, principal.session_id)
        self._system.append_audit(
            actor_type="user",
            actor_id=principal.user_id,
            action="auth.password_changed",
            target_type="user",
            target_id=principal.user_id,
            outcome="success",
            request_id=principal.request_id,
            ip_address=principal.ip_address,
        )

    def list_sessions(self, principal: Principal) -> list[SessionSummary]:
        rows = self._auth.list_active_sessions(principal.user_id)
        return [
            SessionSummary(
                id=str(row["id"]),
                user_agent=str(row["user_agent"]) if row["user_agent"] else None,
                ip_address=str(row["ip_address"]) if row["ip_address"] else None,
                expires_at=str(row["expires_at"]),
                last_seen_at=str(row["last_seen_at"]),
                created_at=str(row["created_at"]),
                is_current=str(row["id"]) == principal.session_id,
            )
            for row in rows
        ]

    def revoke_session(self, principal: Principal, session_id: str) -> None:
        allowed_sessions = {s.id for s in self.list_sessions(principal)}
        if session_id not in allowed_sessions and principal.role != UserRole.ADMIN:
            raise forbidden("Cannot revoke another user's session.")
        if not self._auth.revoke_session(session_id):
            raise not_found("Session not found or already revoked.")
        if self._on_revoke_session is not None:
            self._on_revoke_session(session_id)

    def list_api_tokens(self, principal: Principal) -> list[ApiTokenResponse]:
        require_role(principal.role, UserRole.ADMIN)
        return [_token_from_row(row) for row in self._auth.list_api_tokens()]

    def create_api_token(
        self,
        principal: Principal,
        payload: CreateApiTokenRequest,
    ) -> CreatedApiTokenResponse:
        require_role(principal.role, UserRole.ADMIN)
        invalid = [s for s in payload.scopes if s not in DOCUMENTED_TOKEN_SCOPES]
        if invalid:
            raise forbidden(
                f"Invalid API token scope(s): {', '.join(invalid)}. "
                f"Valid scopes are: {', '.join(sorted(DOCUMENTED_TOKEN_SCOPES))}."
            )
        # A token may only mint tokens with scopes it holds itself (no escalation).
        beyond = [s for s in payload.scopes if not has_scope(principal, s)]
        if beyond:
            raise forbidden(f"Cannot grant scope(s) the calling token lacks: {', '.join(beyond)}.")
        raw, prefix, token_hash = generate_api_token()
        row = self._auth.create_api_token(
            user_id=principal.user_id,
            name=payload.name.strip(),
            token_prefix=prefix,
            token_hash=token_hash,
            scopes=payload.scopes,
            expires_at=payload.expires_at,
        )
        self._system.append_audit(
            actor_type="user",
            actor_id=principal.user_id,
            action="auth.api_token_created",
            target_type="api_token",
            target_id=str(row["id"]),
            outcome="success",
            request_id=principal.request_id,
            ip_address=principal.ip_address,
        )
        return CreatedApiTokenResponse(token=_token_from_row(row), secret_once=raw)

    def revoke_api_token(self, principal: Principal, token_id: str) -> None:
        require_role(principal.role, UserRole.ADMIN)
        if not self._auth.revoke_api_token(token_id):
            raise not_found("API token not found or already revoked.")
        if self._on_revoke_token is not None:
            self._on_revoke_token(token_id)
        self._system.append_audit(
            actor_type="user",
            actor_id=principal.user_id,
            action="auth.api_token_revoked",
            target_type="api_token",
            target_id=token_id,
            outcome="success",
            request_id=principal.request_id,
            ip_address=principal.ip_address,
        )
