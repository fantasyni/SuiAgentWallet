"""Delegation record — local cache of on-chain Delegation objects."""

from __future__ import annotations

from datetime import datetime
from typing import Optional
from uuid import UUID

from sqlmodel import Column, Field, SQLModel, Text

from suiagent.services.database.models.base import BaseModel, utc_now


class DelegationRecord(BaseModel, table=True):
    """Locally persisted metadata for a Sui Delegation shared object.

    Written after the creation TX confirms; queried by list_delegations.
    On-chain truth is always authoritative — these fields are a cache.
    """

    __tablename__ = "delegations"

    # On-chain identity
    delegation_object_id: str = Field(max_length=100, index=True, nullable=False)
    network: str = Field(default="testnet", max_length=20)

    # Token
    token_type: str = Field(max_length=200)  # e.g. "0x2::sui::SUI"

    # Identities (on-chain)
    owner_address: str = Field(max_length=100, index=True)
    agent_address: str = Field(max_length=100)

    # Constraints (human-readable snapshot — on-chain fields are raw u64)
    max_amount_raw: int = Field(default=0)  # lifetime spending cap (MIST / base units)
    initial_balance_raw: int = Field(default=0)  # initial deposit
    allowed_targets_json: Optional[str] = Field(default=None, sa_column=Column(Text))  # JSON array
    expires_at_ms: int = Field(default=0)

    # Metadata
    label: Optional[str] = Field(default=None, max_length=200)
    tx_digest: str = Field(default="", max_length=100)  # creation TX

    # Cached on-chain status (refreshed by list_delegations with refresh=true)
    is_revoked: Optional[bool] = Field(default=None)
    is_expired: Optional[bool] = Field(default=None)
    spent_amount_raw: Optional[int] = Field(default=None)
    current_balance_raw: Optional[int] = Field(default=None)
    status_checked_at: Optional[datetime] = Field(default=None)

    # Local soft state
    is_archived: bool = Field(default=False)

    # Owner
    user_id: Optional[UUID] = Field(default=None, foreign_key="users.id", index=True)


class DelegationCreate(SQLModel):
    """Payload for saving a new delegation after on-chain creation."""

    delegation_object_id: str
    network: str = "testnet"
    token_type: str
    owner_address: str
    agent_address: str
    max_amount_raw: int
    initial_balance_raw: int
    allowed_targets_json: Optional[str] = None
    expires_at_ms: int
    label: Optional[str] = None
    tx_digest: str = ""


class DelegationRead(SQLModel):
    """Read model returned by the API."""

    id: UUID
    delegation_object_id: str
    network: str
    token_type: str
    owner_address: str
    agent_address: str
    max_amount_raw: int
    initial_balance_raw: int
    allowed_targets_json: Optional[str]
    expires_at_ms: int
    label: Optional[str]
    tx_digest: str
    is_revoked: Optional[bool]
    is_expired: Optional[bool]
    spent_amount_raw: Optional[int]
    current_balance_raw: Optional[int]
    status_checked_at: Optional[datetime]
    is_archived: bool
    created_at: datetime
    updated_at: datetime


class DelegationUpdate(SQLModel):
    """Partial update for a delegation record."""

    label: Optional[str] = None
    is_archived: Optional[bool] = None
    is_revoked: Optional[bool] = None
    is_expired: Optional[bool] = None
    spent_amount_raw: Optional[int] = None
    current_balance_raw: Optional[int] = None
    status_checked_at: Optional[datetime] = None
