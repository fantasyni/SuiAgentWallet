"""Runtime product metadata for SPA (edition, build, version)."""

from __future__ import annotations

from fastapi import APIRouter
from pydantic import BaseModel

from suiagent import __version__ as suiagent_version
from suiagent.config.settings import get_settings

router = APIRouter()


class MetaResponse(BaseModel):
    app_name: str
    edition: str
    version: str
    desktop_mode: bool
    local_mode: bool
    build_git_sha: str
    build_time: str
    offline_registry_configured: bool = False


@router.get("", response_model=MetaResponse)
async def meta() -> MetaResponse:
    s = get_settings()
    return MetaResponse(
        app_name=s.app_name,
        edition=s.edition,
        version=suiagent_version,
        desktop_mode=s.desktop_mode,
        local_mode=s.local_mode,
        build_git_sha=(s.build_git_sha or "").strip(),
        build_time=(s.build_time or "").strip(),
        offline_registry_configured=bool((s.license_offline_registry_path or "").strip()),
    )
