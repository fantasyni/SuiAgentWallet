"""Chain interaction record — on-chain transaction execution audit trail.

Written by the frontend after every Sui PTB execution (delegation creation,
grid orders, cancellations). Linked to chat session and optionally to a
task-manager task for display in the TasksPage detail view.
"""

from __future__ import annotations

from datetime import datetime
from typing import Optional
from uuid import UUID

from sqlmodel import Column, Field, SQLModel, Text

from suiagent.services.database.models.base import BaseModel, utc_now


class ChainInteraction(BaseModel, table=True):
    """A single on-chain transaction produced during agent task execution."""

    __tablename__ = "chain_interactions"

    # Link to chat session (always available — SSE emits this)
    session_id: UUID = Field(index=True, nullable=False)

    # Link to task-manager task (nullable — chat-based PTBs may not have one)
    task_id: Optional[UUID] = Field(default=None, index=True, nullable=True)

    # Link to the specific delegation this transaction used/created (nullable — not all
    # PTBs involve a delegation, e.g. cancel_order works on a BalanceManager directly)
    delegation_object_id: Optional[str] = Field(default=None, max_length=200, index=True, nullable=True)

    # What triggered this
    tool_name: str = Field(max_length=100)   # e.g. "place_grid_orders"
    action: str = Field(max_length=100)      # e.g. "create_delegation", "cancel_order"

    # Outcome
    tx_digest: Optional[str] = Field(default=None, max_length=200, index=True)
    chain_error: Optional[str] = Field(default=None, sa_column=Column(Text))

    created_at: datetime = Field(default_factory=utc_now)


class ChainInteractionCreate(SQLModel):
    """Payload from frontend after PTB execution."""

    session_id: UUID
    task_id: Optional[UUID] = None
    delegation_object_id: Optional[str] = None
    tool_name: str
    action: str
    tx_digest: Optional[str] = None
    chain_error: Optional[str] = None


class ChainInteractionRead(SQLModel):
    """Returned by GET endpoints."""

    id: UUID
    session_id: UUID
    task_id: Optional[UUID] = None
    delegation_object_id: Optional[str] = None
    tool_name: str
    action: str
    tx_digest: Optional[str] = None
    chain_error: Optional[str] = None
    created_at: datetime
