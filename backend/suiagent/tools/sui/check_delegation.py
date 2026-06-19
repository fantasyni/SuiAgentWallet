"""Check on-chain delegation state.

Queries the Delegation shared object and returns its full state:
constraints, usage, remaining allowance, and active status.
"""

from __future__ import annotations

import time
from typing import Any

from suiagent.tools.base import BaseTool, ToolCategory, ToolContext, ToolResult
from suiagent.tools.sui.client import DELEGATION_PACKAGE_ID, extract_type_arg, sui_rpc, SuiRpcError


class CheckDelegationTool(BaseTool):
    name = "check_delegation"
    aliases = ["get_delegation", "query_delegation"]
    description = (
        "Query the on-chain Delegation object to see remaining allowance, "
        "expiry time, spending cap usage, allowed targets, and whether it "
        "has been revoked. Call this before every trade to confirm you "
        "still have spending authority."
    )
    category = ToolCategory.SUI
    is_read_only = True
    timeout_sec = 15

    search_hint = "delegation allowance check spending limit remaining balance"

    @property
    def parameters(self) -> dict[str, Any]:
        return {
            "type": "object",
            "properties": {
                "delegation_object_id": {
                    "type": "string",
                    "description": "The Delegation shared object ID on Sui (hex string)",
                },
                "network": {
                    "type": "string",
                    "enum": ["mainnet", "testnet", "devnet"],
                    "default": "devnet",
                    "description": "Sui network to query",
                },
            },
            "required": ["delegation_object_id"],
        }

    async def execute(self, params: dict[str, Any], context: ToolContext) -> Any:
        delegation_id = params["delegation_object_id"]
        network = params.get("network", "devnet")

        # Fetch the Delegation object fields via sui_getObject
        obj = await sui_rpc(network, "sui_getObject", [
            delegation_id,
            {"showContent": True},
        ])

        content = obj.get("data", {}).get("content", {})
        if not content:
            return {
                "error": f"Delegation object {delegation_id} not found",
                "exists": False,
            }

        fields = (
            content.get("fields", {})
            if isinstance(content, dict)
            else {}
        )

        owner_addr = fields.get("owner", "unknown")
        agent_addr = fields.get("agent", "unknown")
        max_amount = int(fields.get("max_amount", 0))
        spent_amount = int(fields.get("spent_amount", 0))
        balance = int(fields.get("balance", 0))
        allowed_targets_raw = fields.get("allowed_targets", [])
        expires_at_ms = int(fields.get("expires_at_ms", 0))
        revoked = fields.get("revoked", False)
        token_type = extract_type_arg(obj.get("data", {}).get("type", ""))

        now_ms = int(time.time() * 1000)
        expired = now_ms >= expires_at_ms if expires_at_ms > 0 else False
        active = not revoked and not expired

        return {
            "delegation_id": delegation_id,
            "exists": True,
            "owner": owner_addr,
            "agent": agent_addr,
            "token_type": token_type,
            "max_amount": max_amount,
            "spent_amount": spent_amount,
            "remaining_allowance": max_amount - spent_amount,
            "current_balance": balance,
            "allowed_targets": allowed_targets_raw,
            "expires_at_ms": expires_at_ms,
            "expired": expired,
            "revoked": revoked,
            "active": active,
            "human": {
                "max": _fmt_amount(max_amount),
                "spent": _fmt_amount(spent_amount),
                "remaining": _fmt_amount(max_amount - spent_amount),
                "balance": _fmt_amount(balance),
                "status": "active" if active else ("revoked" if revoked else "expired"),
                "target_count": len(allowed_targets_raw),
            },
        }


def _fmt_amount(mist: int, decimals: int = 9) -> str:
    """Format a raw u64 amount with decimals for human readability."""
    if decimals == 0:
        return str(mist)
    whole = mist // (10 ** decimals)
    frac = mist % (10 ** decimals)
    return f"{whole}.{frac:0{decimals}d}".rstrip("0").rstrip(".")
