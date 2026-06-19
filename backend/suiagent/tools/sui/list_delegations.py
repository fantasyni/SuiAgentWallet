"""List local delegation records with optional on-chain status refresh."""

from __future__ import annotations

import time
from typing import Any
from uuid import UUID

from sqlmodel import select

from suiagent.tools.base import BaseTool, ToolCategory, ToolContext, NonRetryableToolError
from suiagent.services.database.models.delegation import DelegationRecord
from suiagent.tools.sui.client import extract_type_arg, sui_rpc, SuiRpcError


class ListDelegationsTool(BaseTool):
    name = "list_delegations"
    aliases = ["get_delegations", "my_delegations", "show_delegations", "query_delegations"]
    description = (
        "List all delegation records saved in the local database. "
        "Delegations are created on-chain via create_delegation and then "
        "persisted locally for tracking. "
        "Use refresh_onchain=true to also query the live on-chain state "
        "(revoked, expired, remaining balance, spent amount) for each delegation. "
        "Use this before trading to find available delegations, or to monitor "
        "delegation health and expiry."
    )
    category = ToolCategory.SUI
    is_read_only = True
    timeout_sec = 30

    search_hint = "delegation list query saved local database my delegations"

    @property
    def parameters(self) -> dict[str, Any]:
        return {
            "type": "object",
            "properties": {
                "network": {
                    "type": "string",
                    "enum": ["mainnet", "testnet", "devnet"],
                    "default": "testnet",
                },
                "refresh_onchain": {
                    "type": "boolean",
                    "default": False,
                    "description": (
                        "If true, also query the on-chain Delegation object for "
                        "each record to get live status (revoked, expired, "
                        "remaining balance, spent amount). This takes longer "
                        "but gives accurate real-time data."
                    ),
                },
                "include_archived": {
                    "type": "boolean",
                    "default": False,
                    "description": "If true, also include archived delegations.",
                },
            },
            "required": [],
        }

    async def execute(self, params: dict[str, Any], context: ToolContext) -> Any:
        network = params.get("network") or context.extra.get("sui_network", "testnet")
        refresh = bool(params.get("refresh_onchain", False))
        include_archived = bool(params.get("include_archived", False))

        db = context.db
        if db is None:
            raise NonRetryableToolError("Database not available in tool context")

        # Query local records — scoped to the current user
        stmt = select(DelegationRecord)
        if context.user_id:
            try:
                uid = UUID(context.user_id) if isinstance(context.user_id, str) else context.user_id
                stmt = stmt.where(DelegationRecord.user_id == uid)
            except (ValueError, TypeError):
                pass
        if not include_archived:
            stmt = stmt.where(DelegationRecord.is_archived == False)  # noqa: E712
        stmt = stmt.order_by(DelegationRecord.created_at.desc())

        result = await db.execute(stmt)
        records = list(result.scalars().all())

        if not records:
            return {
                "delegations": [],
                "count": 0,
                "_note": (
                    "No delegation records found. Use create_delegation to create "
                    "one on-chain, then save it via the frontend. Or check that "
                    "the network and user match."
                ),
            }

        # Optionally refresh from on-chain
        delegations = []
        for rec in records:
            d = {
                "id": str(rec.id),
                "delegation_object_id": rec.delegation_object_id,
                "network": rec.network,
                "token_type": rec.token_type,
                "agent_address": rec.agent_address,
                "owner_address": rec.owner_address,
                "max_amount_raw": rec.max_amount_raw,
                "initial_balance_raw": rec.initial_balance_raw,
                "allowed_targets": rec.allowed_targets_json,
                "expires_at_ms": rec.expires_at_ms,
                "label": rec.label,
                "tx_digest": rec.tx_digest,
                "is_archived": rec.is_archived,
                "cached": {
                    "is_revoked": rec.is_revoked,
                    "is_expired": rec.is_expired,
                    "spent_amount_raw": rec.spent_amount_raw,
                    "current_balance_raw": rec.current_balance_raw,
                    "status_checked_at": rec.status_checked_at.isoformat()
                    if rec.status_checked_at
                    else None,
                },
                "created_at": rec.created_at.isoformat() if rec.created_at else None,
            }

            if refresh and rec.delegation_object_id:
                onchain = await _fetch_onchain_status(rec.delegation_object_id, network)
                if onchain:
                    d["onchain"] = onchain
                    # Update cache
                    rec.is_revoked = onchain.get("revoked")
                    rec.is_expired = onchain.get("expired")
                    rec.spent_amount_raw = onchain.get("spent_amount")
                    rec.current_balance_raw = onchain.get("current_balance")
                    from datetime import datetime, timezone
                    rec.status_checked_at = datetime.now(timezone.utc).replace(tzinfo=None)
                    rec.updated_at = datetime.now(timezone.utc).replace(tzinfo=None)
                    # Persist to DB — execute() owns its own session, so
                    # add the record back to a session and commit.
                    await _persist_cache_update(rec, db)

            delegations.append(d)

        return {
            "delegations": delegations,
            "count": len(delegations),
            "refreshed_from_chain": refresh,
            "_note": (
                "Each delegation record represents an on-chain Delegation shared "
                "object. Use the delegation_object_id with check_delegation for "
                "full details, and with place_grid_orders to spend from it."
            ),
        }


async def _fetch_onchain_status(
    delegation_id: str, network: str
) -> dict[str, Any] | None:
    """Query on-chain delegation state. Mirrors check_delegation logic."""
    try:
        obj = await sui_rpc(network, "sui_getObject", [
            delegation_id,
            {"showContent": True},
        ])
    except SuiRpcError:
        return None

    content = obj.get("data", {}).get("content", {}) if isinstance(obj, dict) else {}
    if not content:
        return None

    fields = content.get("fields", {}) if isinstance(content, dict) else {}
    if not fields:
        return None

    now_ms = int(time.time() * 1000)
    expires_at = int(fields.get("expires_at_ms", 0))
    expired = now_ms >= expires_at if expires_at > 0 else False
    revoked = bool(fields.get("revoked", False))
    active = not revoked and not expired

    return {
        "active": active,
        "revoked": revoked,
        "expired": expired,
        "max_amount": int(fields.get("max_amount", 0)),
        "spent_amount": int(fields.get("spent_amount", 0)),
        "current_balance": int(fields.get("balance", 0)),
        "remaining_allowance": int(fields.get("max_amount", 0))
        - int(fields.get("spent_amount", 0)),
        "owner": str(fields.get("owner", "")),
        "agent": str(fields.get("agent", "")),
        "token_type": extract_type_arg(obj.get("data", {}).get("type", "")),
    }


async def _persist_cache_update(rec: DelegationRecord, db) -> None:
    """Persist refreshed on-chain status back to the DelegationRecord."""
    try:
        from suiagent.services.database.service import DatabaseService
        if isinstance(db, DatabaseService):
            async with db.session() as session:
                await session.merge(rec)
                await session.commit()
    except Exception:
        pass  # best-effort — on-chain data is authoritative
