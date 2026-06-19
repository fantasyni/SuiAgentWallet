"""Order record — local cache of on-chain Deepbook order events."""

from __future__ import annotations

from datetime import datetime
from typing import Optional
from uuid import UUID

from sqlmodel import Column, Field, SQLModel, Text

from suiagent.services.database.models.base import BaseModel


class OrderRecord(BaseModel, table=True):
    """Locally persisted metadata for a Deepbook limit order.

    Written after the OrderPlaced event is observed in the transaction
    effects. On-chain truth is always authoritative.
    """

    __tablename__ = "order_records"

    # On-chain identity
    order_id: str = Field(max_length=100, index=True, nullable=False)
    pool_id: str = Field(default="", max_length=100)
    pool_key: str = Field(default="", max_length=50)

    # Relationships
    balance_manager_id: str = Field(default="", max_length=100)
    delegation_id: str = Field(default="", max_length=100)
    user_id: Optional[UUID] = Field(default=None, foreign_key="users.id", index=True)

    # Order details
    side: str = Field(default="ask", max_length=10)  # "bid" or "ask"
    price_raw: int = 0
    quantity_raw: int = 0
    network: str = Field(default="testnet", max_length=20)

    # Status
    status: str = Field(default="open", max_length=20)  # open / filled / cancelled
    filled_raw: int = 0

    # Tx that placed it
    tx_digest: str = Field(default="", max_length=100)


class OrderRecordCreate(SQLModel):
    """Payload for POST /api/v1/sui/orders."""

    order_id: str
    pool_id: str = ""
    pool_key: str = ""
    balance_manager_id: str = ""
    delegation_id: str = ""
    side: str = "ask"
    price_raw: int = 0
    quantity_raw: int = 0
    network: str = "testnet"
    tx_digest: str = ""


class OrderRecordRead(SQLModel):
    """Read model returned by the API."""

    id: UUID
    order_id: str
    pool_id: str
    pool_key: str
    balance_manager_id: str
    delegation_id: str
    side: str
    price_raw: int
    quantity_raw: int
    network: str
    status: str
    filled_raw: int
    tx_digest: str
    created_at: datetime
    updated_at: datetime
