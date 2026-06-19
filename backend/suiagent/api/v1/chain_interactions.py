"""API endpoints for chain interaction records.

The frontend POSTs here after every PTB execution so the TasksPage and
DelegationList can display on-chain outcomes (tx digest or error) alongside
task and delegation details.
"""

from __future__ import annotations

import logging
from uuid import UUID

from fastapi import APIRouter, Depends, Query
from sqlmodel import select

from suiagent.services.database import DatabaseService, get_database_service
from suiagent.services.database.models.chain_interaction import (
    ChainInteraction,
    ChainInteractionCreate,
    ChainInteractionRead,
)

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/chain-interactions", tags=["chain-interactions"])


@router.post("", response_model=ChainInteractionRead, status_code=201)
async def record_chain_interaction(
    payload: ChainInteractionCreate,
    db: DatabaseService = Depends(get_database_service),
):
    """Record an on-chain interaction result after PTB execution."""
    rec = ChainInteraction(
        session_id=payload.session_id,
        task_id=payload.task_id,
        delegation_object_id=payload.delegation_object_id,
        tool_name=payload.tool_name,
        action=payload.action,
        tx_digest=payload.tx_digest,
        chain_error=payload.chain_error,
    )
    async with db.session() as session:
        session.add(rec)
        await session.flush()
        await session.refresh(rec)
        return _to_read(rec)


@router.get("", response_model=list[ChainInteractionRead])
async def list_chain_interactions(
    session_id: UUID | None = Query(default=None),
    task_id: UUID | None = Query(default=None),
    delegation_id: str | None = Query(default=None),
    db: DatabaseService = Depends(get_database_service),
):
    """List chain interaction records by session, task, or delegation."""
    async with db.session() as session:
        stmt = select(ChainInteraction).order_by(ChainInteraction.created_at.desc())

        if task_id is not None:
            stmt = stmt.where(ChainInteraction.task_id == task_id)
        elif session_id is not None:
            stmt = stmt.where(ChainInteraction.session_id == session_id)
        elif delegation_id is not None:
            stmt = stmt.where(ChainInteraction.delegation_object_id == delegation_id)
        else:
            return []

        result = await session.execute(stmt)
        records = list(result.scalars().all())
        return [_to_read(r) for r in records]


def _to_read(rec: ChainInteraction) -> ChainInteractionRead:
    return ChainInteractionRead(
        id=rec.id,
        session_id=rec.session_id,
        task_id=rec.task_id,
        delegation_object_id=rec.delegation_object_id,
        tool_name=rec.tool_name,
        action=rec.action,
        tx_digest=rec.tx_digest,
        chain_error=rec.chain_error,
        created_at=rec.created_at,
    )
