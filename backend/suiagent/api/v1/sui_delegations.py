"""API endpoints for managing local delegation records.

Delegations are created on-chain via the create_delegation tool (returns PTB),
executed by the frontend (zkLogin → build + sign + submit), and then persisted
here so list_delegations can find them later.
"""

from __future__ import annotations

import logging
from datetime import timezone, datetime
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException
from sqlmodel import select

from suiagent.services.auth import CurrentUserId
from suiagent.services.database import DatabaseService, get_database_service
from suiagent.services.database.models.delegation import (
    DelegationCreate,
    DelegationRead,
    DelegationRecord,
    DelegationUpdate,
)
from suiagent.services.database.models.order_record import (
    OrderRecord,
    OrderRecordCreate,
    OrderRecordRead,
)

logger = logging.getLogger(__name__)

router = APIRouter()


@router.post("/delegations", response_model=DelegationRead, status_code=201)
async def save_delegation(
    payload: DelegationCreate,
    user_id: CurrentUserId,
    db: DatabaseService = Depends(get_database_service),
):
    """Save a delegation record after successful on-chain creation.

    Called by the frontend after the creation TX is confirmed.
    The delegation_object_id comes from the transaction effects
    (DelegationCreated event or effects.created objects).
    """
    now = datetime.now(timezone.utc).replace(tzinfo=None)
    rec = DelegationRecord(
        user_id=user_id if isinstance(user_id, UUID) else UUID(user_id) if user_id else None,
        delegation_object_id=payload.delegation_object_id,
        network=payload.network,
        token_type=payload.token_type,
        owner_address=payload.owner_address,
        agent_address=payload.agent_address,
        max_amount_raw=payload.max_amount_raw,
        initial_balance_raw=payload.initial_balance_raw,
        allowed_targets_json=payload.allowed_targets_json,
        expires_at_ms=payload.expires_at_ms,
        label=payload.label,
        tx_digest=payload.tx_digest,
        is_archived=False,
        created_at=now,
        updated_at=now,
    )
    async with db.session() as session:
        session.add(rec)
        await session.flush()
        return _to_read(rec)


@router.get("/delegations", response_model=list[DelegationRead])
async def list_delegations(
    user_id: CurrentUserId,
    include_archived: bool = False,
    owner_address: str | None = None,
    db: DatabaseService = Depends(get_database_service),
):
    """List saved delegation records, optionally filtered by owner_address."""
    async with db.session() as session:
        stmt = select(DelegationRecord)
        if not include_archived:
            stmt = stmt.where(DelegationRecord.is_archived == False)  # noqa: E712
        if owner_address:
            stmt = stmt.where(DelegationRecord.owner_address == owner_address)
        stmt = stmt.order_by(DelegationRecord.created_at.desc())
        result = await session.execute(stmt)
        records = list(result.scalars().all())
        return [_to_read(r) for r in records]


@router.get("/delegations/{record_id}", response_model=DelegationRead)
async def get_delegation(
    record_id: UUID,
    db: DatabaseService = Depends(get_database_service),
):
    """Get a single delegation record by its local ID."""
    async with db.session() as session:
        rec = await session.get(DelegationRecord, record_id)
        if rec is None:
            raise HTTPException(status_code=404, detail="Delegation not found")
        return _to_read(rec)


@router.patch("/delegations/{record_id}", response_model=DelegationRead)
async def update_delegation(
    record_id: UUID,
    payload: DelegationUpdate,
    db: DatabaseService = Depends(get_database_service),
):
    """Update a delegation record."""
    async with db.session() as session:
        rec = await session.get(DelegationRecord, record_id)
        if rec is None:
            raise HTTPException(status_code=404, detail="Delegation not found")
        if payload.label is not None:
            rec.label = payload.label
        if payload.is_archived is not None:
            rec.is_archived = payload.is_archived
        if payload.is_revoked is not None:
            rec.is_revoked = payload.is_revoked
        if payload.is_expired is not None:
            rec.is_expired = payload.is_expired
        if payload.spent_amount_raw is not None:
            rec.spent_amount_raw = payload.spent_amount_raw
        if payload.current_balance_raw is not None:
            rec.current_balance_raw = payload.current_balance_raw
        if payload.status_checked_at is not None:
            rec.status_checked_at = payload.status_checked_at
        rec.updated_at = datetime.now(timezone.utc).replace(tzinfo=None)
        session.add(rec)
        await session.flush()
        await session.refresh(rec)
        return _to_read(rec)


@router.delete("/delegations/{record_id}", status_code=204)
async def delete_delegation(
    record_id: UUID,
    db: DatabaseService = Depends(get_database_service),
):
    """Permanently delete a delegation record. Use PATCH to archive instead."""
    async with db.session() as session:
        rec = await session.get(DelegationRecord, record_id)
        if rec is None:
            raise HTTPException(status_code=404, detail="Delegation not found")
        await session.delete(rec)


# ── Order records ──────────────────────────────────────────────────────────


@router.post("/orders", response_model=OrderRecordRead, status_code=201)
async def save_order(
    payload: OrderRecordCreate,
    user_id: CurrentUserId,
    db: DatabaseService = Depends(get_database_service),
):
    """Save an order record after OrderPlaced event is observed."""
    rec = OrderRecord(
        user_id=user_id if isinstance(user_id, UUID) else UUID(user_id) if user_id else None,
        order_id=payload.order_id,
        pool_id=payload.pool_id,
        pool_key=payload.pool_key,
        balance_manager_id=payload.balance_manager_id,
        delegation_id=payload.delegation_id,
        side=payload.side,
        price_raw=payload.price_raw,
        quantity_raw=payload.quantity_raw,
        network=payload.network,
        tx_digest=payload.tx_digest,
    )
    async with db.session() as session:
        session.add(rec)
        await session.flush()
        return _order_to_read(rec)


@router.get("/orders", response_model=list[OrderRecordRead])
async def list_orders(
    user_id: CurrentUserId,
    balance_manager_id: str | None = None,
    status: str | None = None,
    db: DatabaseService = Depends(get_database_service),
):
    """List saved order records, optionally filtered."""
    async with db.session() as session:
        from sqlmodel import select as _select
        stmt = _select(OrderRecord)
        if balance_manager_id:
            stmt = stmt.where(OrderRecord.balance_manager_id == balance_manager_id)
        if status:
            stmt = stmt.where(OrderRecord.status == status)
        stmt = stmt.order_by(OrderRecord.created_at.desc())
        result = await session.execute(stmt)
        return [_order_to_read(r) for r in result.scalars().all()]


def _order_to_read(rec: OrderRecord) -> OrderRecordRead:
    return OrderRecordRead(
        id=rec.id,
        order_id=rec.order_id,
        pool_id=rec.pool_id,
        pool_key=rec.pool_key,
        balance_manager_id=rec.balance_manager_id,
        delegation_id=rec.delegation_id,
        side=rec.side,
        price_raw=rec.price_raw,
        quantity_raw=rec.quantity_raw,
        network=rec.network,
        status=rec.status,
        filled_raw=rec.filled_raw,
        tx_digest=rec.tx_digest,
        created_at=rec.created_at,
        updated_at=rec.updated_at,
    )


def _to_read(rec: DelegationRecord) -> DelegationRead:
    return DelegationRead(
        id=rec.id,
        delegation_object_id=rec.delegation_object_id,
        network=rec.network,
        token_type=rec.token_type,
        owner_address=rec.owner_address,
        agent_address=rec.agent_address,
        max_amount_raw=rec.max_amount_raw,
        initial_balance_raw=rec.initial_balance_raw,
        allowed_targets_json=rec.allowed_targets_json,
        expires_at_ms=rec.expires_at_ms,
        label=rec.label,
        tx_digest=rec.tx_digest,
        is_revoked=rec.is_revoked,
        is_expired=rec.is_expired,
        spent_amount_raw=rec.spent_amount_raw,
        current_balance_raw=rec.current_balance_raw,
        status_checked_at=rec.status_checked_at,
        is_archived=rec.is_archived,
        created_at=rec.created_at,
        updated_at=rec.updated_at,
    )
