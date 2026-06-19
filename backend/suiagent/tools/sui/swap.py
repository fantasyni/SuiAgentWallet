"""Swap tokens on DeepBook v3 using a delegation.

Unlike place_grid_orders which routes through a BalanceManager (requiring
the delegation token type to match the pool's base token), swap calls the
pool directly — delegation::spend returns Coin<T>, and pool::swap accepts
it regardless of whether T is the pool's base or quote token.
"""

from __future__ import annotations

import time
from typing import Any

from suiagent.tools.base import (
    BaseTool,
    NonRetryableToolError,
    ToolCategory,
    ToolContext,
)
from suiagent.tools.sui.client import (
    DELEGATION_PACKAGE_ID,
    extract_type_arg,
    get_deepbook_package,
    get_known_pools,
    sui_rpc,
    SuiRpcError,
)
from suiagent.tools.sui.guardian import assess_swap, report_to_dict

FLOAT_SCALAR = 1_000_000_000

# ── Pool metadata (mirrors deepbook_trade._POOL_META) ──────────────────


def _make_pool_meta(
    base_type: str,
    quote_type: str,
    base_scalar: int,
    quote_scalar: int,
) -> dict[str, Any]:
    return {
        "base_type": base_type,
        "quote_type": quote_type,
        "base_scalar": base_scalar,
        "quote_scalar": quote_scalar,
    }


_POOL_META: dict[str, dict[str, dict[str, Any]]] = {
    "testnet": {
        "SUI_DBUSDC": _make_pool_meta(
            base_type="0x2::sui::SUI",
            quote_type="0xf7152c05930480cd740d7311b5b8b45c6f488e3a53a11c3f74a6fac36a52e0d7::DBUSDC::DBUSDC",
            base_scalar=1_000_000_000,
            quote_scalar=1_000_000,
        ),
        "DEEP_SUI": _make_pool_meta(
            base_type="0x36dbef866a1d62bf7328989a10fb2f07d769f4ee587c0de4a0a256e57e0a58a8::deep::DEEP",
            quote_type="0x2::sui::SUI",
            base_scalar=1_000_000,
            quote_scalar=1_000_000_000,
        ),
    },
    "mainnet": {
        "SUI_USDC": _make_pool_meta(
            base_type="0x2::sui::SUI",
            quote_type="0xdba34672e30cb065b1f93e3ab55318768fd6fef66c15942c9f7cb846e2f900e7::usdc::USDC",
            base_scalar=1_000_000_000,
            quote_scalar=1_000_000,
        ),
    },
}


def _get_pool_meta(network: str, pool_key: str) -> dict[str, Any] | None:
    meta = _POOL_META.get(network, {}) or _POOL_META.get("testnet", {})
    return meta.get(pool_key)


# ═════════════════════════════════════════════════════════════════════
# SwapTool
# ═════════════════════════════════════════════════════════════════════


class SwapTool(BaseTool):
    name = "swap"
    aliases = ["swap_tokens", "trade", "swap_exact"]
    description = (
        "Swap tokens on DeepBook v3 using a delegation. "
        "Unlike place_grid_orders, this does NOT go through a BalanceManager — "
        "delegation::spend returns Coin<T>, and pool::swap accepts it directly "
        "regardless of whether T is the pool's base or quote token. "
        "Use this when the delegation token type doesn't match the pool's base "
        "token (e.g. SUI delegation on DEEP_SUI pool). "
        "The swap direction is determined automatically: if the delegation "
        "holds the base token you sell base→quote, if it holds quote you sell "
        "quote→base. "
        "IMPORTANT: This tool returns a PTB that is AUTO-EXECUTED by the "
        "frontend. Do NOT tell the user to approve or sign — execution is "
        "automatic via zkLogin. After calling this tool, wait for the "
        "execution result confirmation before reporting results."
    )
    category = ToolCategory.SUI
    is_destructive = True
    timeout_sec = 30

    search_hint = "swap trade exchange token pool direct"

    @property
    def parameters(self) -> dict[str, Any]:
        return {
            "type": "object",
            "properties": {
                "pool_key": {
                    "type": "string",
                    "description": "Pool identifier, e.g. 'SUI_DBUSDC', 'DEEP_SUI', 'SUI_USDC'",
                },
                "delegation_object_id": {
                    "type": "string",
                    "description": "The Delegation shared object ID to spend from.",
                },
                "amount": {
                    "type": "number",
                    "description": (
                        "Amount of the delegation's token to swap, in whole units "
                        "(e.g. 1.0 = 1 SUI, 50.0 = 50 DEEP)."
                    ),
                },
                "min_out_amount": {
                    "type": "number",
                    "description": (
                        "Minimum amount of the output token to receive, in whole "
                        "units. Protects against slippage. If the swap would return "
                        "less than this, the transaction reverts."
                    ),
                },
            },
            "required": [
                "pool_key",
                "delegation_object_id",
                "amount",
            ],
        }

    async def execute(self, params: dict[str, Any], _context: ToolContext) -> Any:
        network = params.get("network", "testnet")
        pool_key = params["pool_key"]
        delegation_id = params["delegation_object_id"]
        amount_human = float(params["amount"])
        min_out = float(params["min_out_amount"]) if "min_out_amount" in params else None

        # Resolve pool
        known_pools = get_known_pools(network)
        pool_id = known_pools.get(pool_key)
        if not pool_id:
            raise NonRetryableToolError(
                f"Unknown pool key '{pool_key}' for {network}. Known: {list(known_pools)}"
            )

        meta = _get_pool_meta(network, pool_key)
        if not meta:
            raise NonRetryableToolError(
                f"No metadata for pool '{pool_key}' on {network}."
            )

        base_type = meta["base_type"]
        quote_type = meta["quote_type"]
        base_scalar = meta["base_scalar"]
        quote_scalar = meta["quote_scalar"]

        # ── Validate delegation ──
        try:
            deleg_obj = await sui_rpc(network, "sui_getObject", [
                delegation_id,
                {"showType": True, "showContent": True},
            ])
        except SuiRpcError:
            raise NonRetryableToolError(
                f"Delegation {delegation_id} not found on-chain."
            )

        deleg_data = deleg_obj.get("data", {}) if isinstance(deleg_obj, dict) else {}
        deleg_type_full = deleg_data.get("type", "")
        deleg_token = extract_type_arg(deleg_type_full)
        deleg_content = deleg_data.get("content", {}) if isinstance(deleg_data, dict) else {}
        deleg_fields = deleg_content.get("fields", {}) if isinstance(deleg_content, dict) else {}

        # Token type must match either base or quote
        if not deleg_token or (deleg_token != base_type and deleg_token != quote_type):
            raise NonRetryableToolError(
                f"Delegation {delegation_id} holds '{deleg_token}', but pool "
                f"'{pool_key}' trades base='{base_type}', quote='{quote_type}'. "
                f"The delegation token must match either base or quote."
            )

        # Determine swap direction
        sell_base = deleg_token == base_type  # True → sell base get quote; False → sell quote get base
        out_token = quote_type if sell_base else base_type
        out_scalar = quote_scalar if sell_base else base_scalar
        in_scalar = base_scalar if sell_base else quote_scalar

        # Check active
        revoked = bool(deleg_fields.get("revoked", False))
        if revoked:
            raise NonRetryableToolError(
                f"Delegation {delegation_id} has been revoked."
            )

        now_ms = int(time.time() * 1000)
        expires_at_ms = int(deleg_fields.get("expires_at_ms", 0))
        if expires_at_ms > 0 and now_ms >= expires_at_ms:
            raise NonRetryableToolError(
                f"Delegation {delegation_id} expired at "
                f"{time.strftime('%Y-%m-%d %H:%M:%S', time.localtime(expires_at_ms / 1000))}."
            )

        # Check balance and allowance
        balance_raw = int(deleg_fields.get("balance", 0))
        max_amount = int(deleg_fields.get("max_amount", 0))
        spent_amount = int(deleg_fields.get("spent_amount", 0))
        remaining_allowance = max_amount - spent_amount

        if balance_raw <= 0:
            raise NonRetryableToolError(
                f"Delegation {delegation_id} has zero balance."
            )
        if remaining_allowance <= 0:
            raise NonRetryableToolError(
                f"Delegation {delegation_id} has reached its lifetime cap."
            )

        # Convert amounts
        amount_raw = int(amount_human * in_scalar)
        if amount_raw <= 0:
            raise NonRetryableToolError("amount must be > 0")
        if amount_raw > balance_raw:
            raise NonRetryableToolError(
                f"Insufficient balance: need {amount_raw}, have {balance_raw}."
            )
        if amount_raw > remaining_allowance:
            raise NonRetryableToolError(
                f"Would exceed lifetime cap: need {amount_raw}, remaining {remaining_allowance}."
            )

        min_out_raw = int(min_out * out_scalar) if min_out is not None else 0

        dp_pkg = get_deepbook_package(network)

        # ── Build PTB ──
        # 0. delegation::spend → Coin<deleg_token>
        # 1. coin::zero<DEEP> → Coin<DEEP> (zero; fees paid in input token)
        # 2. pool::swap_exact_quote_for_base<Base,Quote>(pool, coin, deep_coin, min_out, clock)
        # 3. transfer output to sender (result index 2 returns 3 coins; output is index [sell_base ? 1 : 0])
        deep_coin_type = "0x36dbef866a1d62bf7328989a10fb2f07d769f4ee587c0de4a0a256e57e0a58a8::deep::DEEP"
        swap_fn = f"swap_exact_{'base' if sell_base else 'quote'}_for_{'quote' if sell_base else 'base'}"
        instructions: list[dict[str, Any]] = [
            {
                "kind": "moveCall",
                "label": "delegation_spend",
                "target": f"{DELEGATION_PACKAGE_ID}::delegation::spend",
                "typeArguments": [deleg_token],
                "arguments": [
                    {"kind": "object", "id": delegation_id, "object_kind": "shared"},
                    {"kind": "pure", "type": "u64", "value": str(amount_raw)},
                    {"kind": "pure", "type": "address", "value": dp_pkg},
                    {"kind": "object", "id": "0x6", "object_kind": "shared"},
                ],
            },
            {
                "kind": "moveCall",
                "label": "zero_deep",
                "target": "0x2::coin::zero",
                "typeArguments": [deep_coin_type],
                "arguments": [],
            },
            {
                "kind": "moveCall",
                "label": "swap",
                "target": f"{dp_pkg}::pool::{swap_fn}",
                "typeArguments": [base_type, quote_type],
                "arguments": [
                    {"kind": "object", "id": pool_id},
                    {"kind": "result", "index": 0},       # coin from spend
                    {"kind": "result", "index": 1},       # zero DEEP coin
                    {"kind": "pure", "type": "u64", "value": str(min_out_raw)},
                    {"kind": "object", "id": "0x6", "object_kind": "shared"},
                ],
            },
            {
                "kind": "transferObjects",
                "label": "transfer_output",
                "arguments": [
                    {"kind": "result", "index": 2, "resultIndex": 0},   # Coin<Base> — the output we want
                    {"kind": "pure", "type": "address", "value": "$sender"},
                ],
            },
            {
                "kind": "transferObjects",
                "label": "transfer_leftover_quote",
                "arguments": [
                    {"kind": "result", "index": 2, "resultIndex": 1},   # Coin<Quote> — leftover
                    {"kind": "pure", "type": "address", "value": "$sender"},
                ],
            },
            {
                "kind": "transferObjects",
                "label": "transfer_leftover_deep",
                "arguments": [
                    {"kind": "result", "index": 2, "resultIndex": 2},   # Coin<DEEP> — leftover fee
                    {"kind": "pure", "type": "address", "value": "$sender"},
                ],
            },
        ]

        direction_label = (
            f"{_short_type(deleg_token)} → {_short_type(out_token)}"
        )

        # ── Guardian risk assessment ──
        guardian_report = await assess_swap(
            network=network,
            pool_key=pool_key,
            pool_id=pool_id,
            delegation_id=delegation_id,
            amount_human=amount_human,
            amount_raw=amount_raw,
            min_out_human=min_out,
            min_out_raw=min_out_raw,
            in_token_label=_short_type(deleg_token),
            out_token_label=_short_type(out_token),
            base_scalar=in_scalar,
            balance_raw=balance_raw,
            max_amount=max_amount,
            spent_amount=spent_amount,
            expires_at_ms=expires_at_ms,
            instruction_count=len(instructions),
            query_onchain=True,
        )

        return {
            "status": "prepared",
            "action": "swap",
            "summary": {
                "pool_key": pool_key,
                "pool_id": pool_id,
                "delegation_id": delegation_id,
                "direction": direction_label,
                "amount_in": f"{amount_human} ({amount_raw} raw)",
                "min_out": f"{min_out} ({min_out_raw} raw)" if min_out is not None else "none",
            },
            "ptb_instructions": {
                "_schema": "1.0",
                "_note": (
                    f"Swap {direction_label} on DeepBook v3 pool '{pool_key}'. "
                    "Step 0 calls delegation::spend to release funds. "
                    "Step 1 calls pool::swap to exchange tokens. "
                    "Step 2 transfers the output tokens to the sender."
                ),
                "instructions": instructions,
            },
            "guardian": report_to_dict(guardian_report),
        }


def _short_type(t: str) -> str:
    parts = t.split("::")
    return parts[-1] if parts else t
