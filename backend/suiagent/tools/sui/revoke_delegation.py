"""Revoke a delegation and return remaining funds to the owner.

Builds PTB instructions for delegation::revoke<T> that permanently
disables the delegation and returns the locked balance to the owner.
"""

from __future__ import annotations

from typing import Any

from suiagent.tools.base import BaseTool, NonRetryableToolError, ToolCategory, ToolContext
from suiagent.tools.sui.client import DELEGATION_PACKAGE_ID


class RevokeDelegationTool(BaseTool):
    name = "revoke_delegation"
    aliases = ["revoke", "cancel_delegation", "close_delegation"]
    description = (
        "Permanently revoke a delegation and return all remaining funds "
        "to the owner. After revocation, all future spend() calls on this "
        "delegation will fail with ERevoked. "
        "Only the delegation owner can revoke. "
        "Use this to recover funds from an unused or compromised delegation."
    )
    category = ToolCategory.SUI
    is_destructive = True
    timeout_sec = 30

    search_hint = "revoke delegation cancel close return funds recover"

    @property
    def parameters(self) -> dict[str, Any]:
        return {
            "type": "object",
            "properties": {
                "delegation_object_id": {
                    "type": "string",
                    "description": "The Delegation shared object ID to revoke",
                },
                "token_type": {
                    "type": "string",
                    "description": (
                        "The coin type of the delegation, e.g. '0x2::sui::SUI'"
                    ),
                },
                "network": {
                    "type": "string",
                    "enum": ["mainnet", "testnet", "devnet"],
                    "default": "testnet",
                },
            },
            "required": ["delegation_object_id", "token_type"],
        }

    async def execute(self, params: dict[str, Any], _context: ToolContext) -> Any:
        delegation_id = params["delegation_object_id"]
        token_type = params["token_type"]

        if not delegation_id or not delegation_id.startswith("0x"):
            raise NonRetryableToolError(
                f"Invalid delegation_object_id: {delegation_id}"
            )

        # Build the Coin type for the transfer (e.g. 0x2::coin::Coin<0x2::sui::SUI>)
        coin_type = f"0x2::coin::Coin<{token_type}>"

        return {
            "status": "prepared",
            "action": "revoke_delegation",
            "summary": {
                "delegation_object_id": delegation_id,
                "token_type": token_type,
            },
            "ptb_instructions": {
                "_schema": "1.0",
                "_note": (
                    "Step 0: delegation::revoke<T> sets revoked=true and returns "
                    "remaining balance as Coin<T>. "
                    "Step 1: transfer::public_transfer sends the returned Coin to "
                    "the owner ($sender = zkLogin user). "
                    "Both steps in one PTB — atomic."
                ),
                "instructions": [
                    {
                        "kind": "moveCall",
                        "label": "revoke_delegation",
                        "target": f"{DELEGATION_PACKAGE_ID}::delegation::revoke",
                        "typeArguments": [token_type],
                        "arguments": [
                            {
                                "kind": "object",
                                "id": delegation_id,
                                "object_kind": "shared",
                            },
                        ],
                    },
                    {
                        "kind": "moveCall",
                        "label": "transfer_to_owner",
                        "target": "0x2::transfer::public_transfer",
                        "typeArguments": [coin_type],
                        "arguments": [
                            {"kind": "result", "index": 0},
                            {
                                "kind": "pure",
                                "type": "address",
                                "value": "$sender",
                            },
                        ],
                    },
                ],
            },
        }
