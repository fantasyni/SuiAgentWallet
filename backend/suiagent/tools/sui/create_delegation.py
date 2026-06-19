"""Create a new on-chain Delegation.

Builds PTB instructions for delegation::create<T> that locks funds
into a shared Delegation object with spending constraints enforced on-chain.
"""

from __future__ import annotations

import json
import logging

from time import time
from typing import Any

from suiagent.tools.base import BaseTool, NonRetryableToolError, ToolCategory, ToolContext
from suiagent.tools.sui.client import DELEGATION_PACKAGE_ID, get_deepbook_package

logger = logging.getLogger(__name__)

# Sentry value — replaced by the frontend with the actual zkLogin wallet address
_SENDER_PLACEHOLDER = "$sender"


class CreateDelegationTool(BaseTool):
    name = "create_delegation"
    aliases = ["new_delegation", "setup_delegation", "delegate_funds"]
    description = (
        "Create a new on-chain Delegation that locks funds and grants the "
        "current zkLogin user spending authority subject to hard limits "
        "(max amount, expiry, allowed targets). The delegation is a Sui "
        "shared object — funds are physically held in the contract and can "
        "only be released through the spend() entry point, which enforces "
        "every constraint. "
        "The current zkLogin user is BOTH the owner AND the agent — they "
        "delegate to themselves. Do NOT ask the user for their address; the "
        "frontend resolves it at execution time. "
        "After creation, the delegation is saved to the local database "
        "automatically so it can be listed and reused. "
        "IMPORTANT: This tool returns a PTB that is AUTO-EXECUTED by the "
        "frontend. Do NOT tell the user to approve or sign — execution is "
        "automatic via zkLogin. After calling this tool, wait for the "
        "execution result confirmation before proceeding."
    )
    category = ToolCategory.SUI
    is_destructive = True
    timeout_sec = 30

    search_hint = "create delegation new delegate funds spending authority limit"

    @property
    def parameters(self) -> dict[str, Any]:
        return {
            "type": "object",
            "properties": {
                "token_type": {
                    "type": "string",
                    "description": (
                        "The coin type for the delegation, e.g. '0x2::sui::SUI'. "
                        "The delegation holds and spends this token type."
                    ),
                },
                "initial_amount": {
                    "type": "number",
                    "description": (
                        "Initial deposit amount in whole units (e.g. 10.0 = 10 SUI). "
                        "For SUI delegations this is split from the gas coin. "
                        "For non-SUI tokens a coin_object_id must be provided."
                    ),
                },
                "coin_object_id": {
                    "type": "string",
                    "description": (
                        "Object ID of an existing coin to split the initial deposit from. "
                        "AUTO-FILLED — omit this. The tool auto-discovers coins from "
                        "the current zkLogin wallet. Do NOT ask the user for this ID."
                    ),
                },
                "owner_address": {
                    "type": "string",
                    "description": (
                        "AUTO-FILLED — omit this. The tool uses the current zkLogin "
                        "wallet address. Do NOT ask the user for their address."
                    ),
                },
                "max_amount": {
                    "type": "number",
                    "description": (
                        "Lifetime cumulative spending cap in whole units. "
                        "Must be >= initial_amount. Can be increased later by the owner."
                    ),
                },
                "expires_in_days": {
                    "type": "integer",
                    "description": "Number of days until the delegation expires (e.g. 1 for 24h, 30 for a month).",
                    "default": 1,
                },
                "expires_in_seconds": {
                    "type": "number",
                    "description": (
                        "Expiry duration in seconds. Takes precedence over expires_in_days. "
                        "Use for sub-day expirations like 600 (= 10 minutes)."
                    ),
                },
                "network": {
                    "type": "string",
                    "enum": ["mainnet", "testnet", "devnet"],
                    "description": (
                        "AUTO-FILLED from wallet UI. Omit this — the current "
                        "network is injected automatically. Do NOT ask the user."
                    ),
                },
                "label": {
                    "type": "string",
                    "description": "Human-readable label for this delegation (saved locally).",
                },
            },
            "required": [
                "token_type",
                "initial_amount",
                "max_amount",
            ],
        }

    async def execute(self, params: dict[str, Any], _context: ToolContext) -> Any:
        # agent_address is always the current zkLogin user — the frontend
        # substitutes $sender with the actual wallet address at execution time.
        network = params.get("network") or _context.extra.get("sui_network", "testnet")
        agent_addr = _SENDER_PLACEHOLDER
        token_type = params["token_type"]
        initial_amount = float(params["initial_amount"])
        max_amount = float(params["max_amount"])
        expires_in_days = int(params.get("expires_in_days", 1))
        expires_in_seconds = float(params["expires_in_seconds"]) if "expires_in_seconds" in params else None
        label = params.get("label")
        coin_object_id = params.get("coin_object_id")

        if initial_amount <= 0:
            raise NonRetryableToolError("initial_amount must be > 0")
        if max_amount < initial_amount:
            raise NonRetryableToolError("max_amount must be >= initial_amount")
        if expires_in_seconds is not None and expires_in_seconds <= 0:
            raise NonRetryableToolError("expires_in_seconds must be > 0")
        if expires_in_days <= 0 and expires_in_seconds is None:
            raise NonRetryableToolError("expires_in_days must be > 0")
        # Determine coin source for the initial deposit.
        # For SUI delegations the gas coin can be split directly.
        # For non-SUI tokens: auto-query wallet via context.extra["sui_address"]
        # (injected from the frontend's zkLogin session) or owner_address param.
        _SUI_TYPE = "0x2::sui::SUI"
        is_sui = token_type == _SUI_TYPE
        if is_sui:
            coin_source: dict[str, Any] = {"kind": "gasCoin"}
        elif coin_object_id:
            coin_source = {"kind": "object", "id": coin_object_id}
        else:
            owner = (
                _context.extra.get("sui_address")
                or params.get("owner_address")
                or await _owner_from_db(_context)
            )
            if not owner:
                # Last resort — the frontend will resolve $sender and query
                # the user's coins at execution time.
                coin_source = {"kind": "walletCoin", "tokenType": token_type}
            else:
                found = await _find_coin(owner, token_type, initial_amount, network)
                if not found:
                    coin_source = {"kind": "walletCoin", "tokenType": token_type}
                else:
                    coin_source = {"kind": "object", "id": found}

        if expires_in_seconds is not None:
            expires_at_ms = int(time() * 1000) + int(expires_in_seconds * 1000)
        else:
            expires_at_ms = int((time() + expires_in_days * 86400) * 1000)

        # Convert amounts to raw MIST (9 decimal places for SUI; for other
        # tokens this conversion is best-effort and the caller should adjust).
        initial_amount_raw = _to_raw_units(initial_amount, token_type)
        max_amount_raw = _to_raw_units(max_amount, token_type)

        # Build allowed_targets — the agent may call spend() with these addresses.
        # Default: the Deepbook package for this network, plus the owner ($sender).
        dp_pkg = get_deepbook_package(network)
        allowed_targets = [dp_pkg, _SENDER_PLACEHOLDER]

        # Build PTB sequence:
        # 0. splitCoins(source, [initial_amount]) → Coin<T>
        # 1. delegation::create<T>(agent, coin, max_amount, expires_at_ms, allowed_targets, clock)
        coin_label = "split_from_gas" if is_sui else f"split_from_{coin_object_id}"
        instructions: list[dict[str, Any]] = [
            {
                "kind": "splitCoins",
                "label": coin_label,
                "arguments": [
                    coin_source,
                    {"kind": "pure", "type": "u64", "value": str(initial_amount_raw)},
                ],
            },
            {
                "kind": "moveCall",
                "label": "create_delegation",
                "target": f"{DELEGATION_PACKAGE_ID}::delegation::create_with_targets",
                "typeArguments": [token_type],
                "arguments": [
                    {"kind": "pure", "type": "address", "value": agent_addr},
                    {"kind": "result", "index": 0},  # coin from splitCoins
                    {"kind": "pure", "type": "u64", "value": str(max_amount_raw)},
                    {"kind": "pure", "type": "u64", "value": str(expires_at_ms)},
                    {"kind": "pure", "type": "vector<address>", "elements": allowed_targets},
                    {"kind": "object", "id": "0x6", "object_kind": "shared"},  # Clock
                ],
            },
        ]

        return {
            "status": "prepared",
            "action": "create_delegation",
            "summary": {
                "token_type": token_type,
                "initial_amount": f"{initial_amount} ({initial_amount_raw} raw)",
                "max_amount": f"{max_amount} ({max_amount_raw} raw)",
                "agent_address": agent_addr,
                "expires_in_days": expires_in_days,
                "expires_at_ms": expires_at_ms,
                "label": label,
            },
            "params_for_db": {
                "network": network,
                "token_type": token_type,
                "agent_address": agent_addr,
                "max_amount_raw": max_amount_raw,
                "initial_balance_raw": initial_amount_raw,
                "allowed_targets_json": json.dumps(allowed_targets),
                "expires_at_ms": expires_at_ms,
                "label": label,
            },
            "ptb_instructions": {
                "_schema": "1.0",
                "_note": (
                    "Creates a new Delegation shared object. "
                    "Step 0 splits the initial balance from the coin source "
                    "(gas coin for SUI, or a provided coin object for other tokens). "
                    "Step 1 calls delegation::create<T> which creates and shares "
                    "the Delegation. The delegation object ID is in the "
                    "DelegationCreated event in transaction effects. "
                    "After execution, save the delegation via POST /api/v1/sui/delegations."
                ),
                "instructions": instructions,
            },
        }


def _to_raw_units(amount: float, token_type: str) -> int:
    """Convert a human amount to raw on-chain units.

    For SUI (9 decimals) this is amount * 1_000_000_000.
    For other known tokens, scale by common decimals.
    """
    # Common decimals
    # SUI = 9, USDC/DBUSDC = 6, DEEP = 6
    if "sui" in token_type.lower() and "::sui::" in token_type.lower():
        decimals = 9
    elif "usdc" in token_type.lower() or "dbusdc" in token_type.lower():
        decimals = 6
    elif "deep" in token_type.lower():
        decimals = 6
    else:
        decimals = 9  # default to 9 (SUI-like)
    return int(amount * (10 ** decimals))


async def _owner_from_db(context: ToolContext) -> str | None:
    """Extract owner address from the current user's existing delegations."""
    try:
        from sqlmodel import select
        from suiagent.services.database.models.delegation import DelegationRecord
        db = context.db
        if db is None:
            return None
        stmt = select(DelegationRecord.owner_address).where(
            DelegationRecord.user_id == context.user_id,
            DelegationRecord.owner_address != None,  # noqa: E711
        ).limit(1)
        result = await db.execute(stmt)
        row = result.first()
        return row[0] if row else None
    except Exception:
        return None


async def _find_coin(
    owner: str, token_type: str, min_amount: float, network: str,
) -> str | None:
    """Look up a suitable coin object in the owner's wallet via RPC."""
    from suiagent.tools.sui.client import sui_rpc, SuiRpcError

    # Determine decimals
    if token_type == "0x2::sui::SUI":
        dec = 9
    elif "deep" in token_type.lower():
        dec = 6
    elif "usdc" in token_type.lower() or "dbusdc" in token_type.lower():
        dec = 6
    else:
        dec = 9
    min_raw = int(min_amount * (10 ** dec))

    filter_type = f"0x2::coin::Coin<{token_type}>"
    logger.info("find_coin_lookup",
                 owner=owner, token_type=token_type, min_amount=min_amount,
                 min_raw=min_raw, network=network, filter=filter_type)

    try:
        result = await sui_rpc(network, "suix_getOwnedObjects", [
            owner,
            {"filter": {"StructType": filter_type}, "options": {"showContent": True}},
            None,
            50,
        ])
    except SuiRpcError as e:
        logger.warning("find_coin_rpc_error", owner=owner, token_type=token_type, error=str(e))
        return None

    logger.info(result)
    objects = result.get("data", []) if isinstance(result, dict) else []
    logger.info("find_coin_objects_found", owner=owner, count=len(objects))
    for obj in objects:
        obj_data = obj.get("data", {}) if isinstance(obj, dict) else {}
        content = obj_data.get("content", {}) if isinstance(obj_data, dict) else {}
        fields = content.get("fields", {}) if isinstance(content, dict) else {}
        balance_str = fields.get("balance", "0")
        balance = int(balance_str) if balance_str else 0
        obj_id = obj_data.get("objectId", "")
        logger.info("find_coin_candidate", object_id=obj_id, balance=balance, min_raw=min_raw)
        if balance >= min_raw:
            logger.info("find_coin_match", object_id=obj_id, balance=balance)
            return obj_id

    logger.warning("find_coin_no_match", owner=owner, token_type=token_type,
                   searched=len(objects), min_raw=min_raw)
    return None
