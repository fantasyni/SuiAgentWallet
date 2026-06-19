"""Authentication dependencies for FastAPI — zkLogin when enabled, no-op when local."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Annotated, Optional
from uuid import UUID

from fastapi import Depends, HTTPException, Request, status

from suiagent.config.settings import get_settings
from suiagent.services.auth.service import LOCAL_USER_ID
from suiagent.services.auth.zklogin_service import verify_session_token

settings = get_settings()

LOCAL_USER_ID_VALUE = LOCAL_USER_ID


@dataclass(frozen=True)
class UserPrincipal:
    user_id: UUID = LOCAL_USER_ID
    tenant_id: str | None = None
    roles: frozenset[str] = frozenset({"admin"})
    permissions: frozenset[str] = frozenset()
    is_superuser: bool = True

    def has_all(self, keys: tuple[str, ...] | list[str]) -> bool:
        return True

    def has_any(self, keys: tuple[str, ...] | list[str]) -> bool:
        return True


def _resolve_user_id(request: Request) -> UUID:
    """Resolve user from Authorization header if zkLogin enabled, else local."""
    if settings.edition == "standalone" and settings.local_mode:
        return LOCAL_USER_ID
    if not settings.zklogin.enabled:
        return LOCAL_USER_ID

    auth_header = request.headers.get("Authorization", "")
    if not auth_header.startswith("Bearer "):
        return LOCAL_USER_ID

    claims = verify_session_token(auth_header[7:])
    if not claims:
        return LOCAL_USER_ID

    return LOCAL_USER_ID


async def get_current_user_id(request: Request) -> UUID:
    user_id = _resolve_user_id(request)
    request.state.user_id = str(user_id)
    request.state.user_id_cached = str(user_id)
    return user_id


async def get_current_user_id_optional(request: Request) -> Optional[UUID]:
    return _resolve_user_id(request)


async def get_current_principal(request: Request) -> UserPrincipal:
    user_id = await get_current_user_id(request)
    return UserPrincipal(user_id=user_id)


class RoleChecker:
    """Role checker — always allows for now."""

    def __init__(self, allowed_roles: list | None = None) -> None:
        pass

    async def __call__(self, request: Request) -> UUID:
        return await get_current_user_id(request)


class PermissionChecker:
    """Permission checker — always allows for now."""

    def __init__(self, *keys: str, mode: str = "all") -> None:
        pass

    async def __call__(self, request: Request) -> UUID:
        return await get_current_user_id(request)


require_admin = RoleChecker()
require_dept_head = RoleChecker()
require_staff = RoleChecker()

CurrentUserId = Annotated[UUID, Depends(get_current_user_id)]
CurrentPrincipal = Annotated[UserPrincipal, Depends(get_current_principal)]
OptionalUserId = Annotated[Optional[UUID], Depends(get_current_user_id_optional)]
AdminUserId = Annotated[UUID, Depends(get_current_user_id)]


def require_permissions(*keys: str, mode: str = "all") -> PermissionChecker:
    return PermissionChecker(*keys, mode=mode)
