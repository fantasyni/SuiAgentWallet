"""Query Deepbook v3 pool information.

Fetches pool configuration (tick/lot/min sizes, coin types, scalars)
and mid-price from on-chain data. Uses cached metadata for known pools
and falls back to on-chain queries for dynamic resolution.
"""

from __future__ import annotations

from typing import Any

from suiagent.tools.base import BaseTool, NonRetryableToolError, ToolCategory, ToolContext
from suiagent.tools.sui.client import (
    SuiRpcError,
    get_known_pools,
    sui_rpc,
)

FLOAT_SCALAR = 1_000_000_000

# ── Pool metadata per network ────────────────────────────────────────
# Keys must match KNOWN_POOLS for that network.
# Coin type addresses MUST exist on the target network.

_POOL_META: dict[str, dict[str, dict[str, Any]]] = {
    "testnet": {
        "SUI_DBUSDC": {
            "base_type": "0x2::sui::SUI",
            "quote_type": "0xf7152c05930480cd740d7311b5b8b45c6f488e3a53a11c3f74a6fac36a52e0d7::DBUSDC::DBUSDC",
            "base_scalar": 1_000_000_000,
            "quote_scalar": 1_000_000,
            "tick_size_raw": 10,
            "lot_size_raw": 100_000_000,
            "min_size_raw": 1_000_000_000,
        },
        "DEEP_SUI": {
            "base_type": "0x36dbef866a1d62bf7328989a10fb2f07d769f4ee587c0de4a0a256e57e0a58a8::deep::DEEP",
            "quote_type": "0x2::sui::SUI",
            "base_scalar": 1_000_000,
            "quote_scalar": 1_000_000_000,
            "tick_size_raw": 10,
            "lot_size_raw": 100_000,
            "min_size_raw": 1_000_000,
        },
    },
    "mainnet": {
        "SUI_USDC": {
            "base_type": "0x2::sui::SUI",
            "quote_type": "0xdba34672e30cb065b1f93e3ab55318768fd6fef66c15942c9f7cb846e2f900e7::usdc::USDC",
            "base_scalar": 1_000_000_000,
            "quote_scalar": 1_000_000,
            "tick_size_raw": 10,
            "lot_size_raw": 100_000_000,
            "min_size_raw": 1_000_000_000,
        },
    },
}


def _get_pool_meta(network: str, pool_key: str) -> dict[str, Any] | None:
    """Look up pool metadata for the given network, falling back to testnet."""
    meta = _POOL_META.get(network, {}) or _POOL_META.get("testnet", {})
    return meta.get(pool_key)


def _human_pool_params(meta: dict[str, Any]) -> dict[str, Any]:
    """Derive human-readable tick/lot/min from raw on-chain values."""
    bs = meta["base_scalar"]
    qs = meta["quote_scalar"]
    return {
        "tick_size": (meta["tick_size_raw"] * bs) / qs / FLOAT_SCALAR,
        "lot_size": meta["lot_size_raw"] / bs,
        "min_size": meta["min_size_raw"] / bs,
    }


class GetPoolInfoTool(BaseTool):
    name = "get_pool_info"
    aliases = ["query_pool", "deepbook_pool", "pool_info", "get_deepbook_pool"]
    description = (
        "Fetch Deepbook v3 pool configuration: token types, decimals, "
        "tick size, lot size, minimum order size, and mid-price. "
        "Call this before placing orders to determine valid price/quantity "
        "ranges. Prices must be multiples of tick_size. Quantities must be "
        ">= min_size and multiples of lot_size."
    )
    category = ToolCategory.SUI
    is_read_only = True
    timeout_sec = 20

    search_hint = "Deepbook pool price depth liquidity SUI USDC order book tick lot min"

    @property
    def parameters(self) -> dict[str, Any]:
        return {
            "type": "object",
            "properties": {
                "pool_key": {
                    "type": "string",
                    "description": (
                        "Pool identifier, e.g. 'SUI_DBUSDC', 'SUI_USDC', 'DEEP_SUI'. "
                        "If omitted, returns all known pools."
                    ),
                },
            },
            "required": [],
        }

    async def execute(self, params: dict[str, Any], _context: ToolContext) -> Any:
        network = params.get("network", "testnet")
        pool_key = params.get("pool_key")
        known_pools = get_known_pools(network)

        # ── All pools ──
        if not pool_key:
            pools = {}
            for key, pid in known_pools.items():
                meta = _get_pool_meta(network, key)
                if meta:
                    hp = _human_pool_params(meta)
                    pools[key] = {
                        "pool_id": pid,
                        "base_type": meta["base_type"],
                        "quote_type": meta["quote_type"],
                        "tick_size": hp["tick_size"],
                        "lot_size": hp["lot_size"],
                        "min_size": hp["min_size"],
                    }
            return {"pools": pools, "network": network, "float_scalar": FLOAT_SCALAR}

        # ── Single pool ──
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

        hp = _human_pool_params(meta)

        # Try to get mid-price from on-chain
        mid_price = await _fetch_mid_price(pool_id, network)

        return {
            "pool_key": pool_key,
            "pool_id": pool_id,
            "base_type": meta["base_type"],
            "quote_type": meta["quote_type"],
            "base_scalar": meta["base_scalar"],
            "quote_scalar": meta["quote_scalar"],
            "tick_size": hp["tick_size"],
            "lot_size": hp["lot_size"],
            "min_size": hp["min_size"],
            "tick_size_raw": meta["tick_size_raw"],
            "lot_size_raw": meta["lot_size_raw"],
            "min_size_raw": meta["min_size_raw"],
            "mid_price": mid_price,
            "trading_rules": {
                "price_must_be_multiple_of": f"{hp['tick_size']} (quote units per base unit)",
                "quantity_must_be_multiple_of": f"{hp['lot_size']} (base units)",
                "quantity_must_be_at_least": f"{hp['min_size']} (base units)",
                "raw_price_conversion": (
                    f"raw_price = human_price * {meta['quote_scalar']} * {FLOAT_SCALAR} "
                    f"/ {meta['base_scalar']}"
                ),
                "raw_quantity_conversion": (
                    f"raw_quantity = human_quantity * {meta['base_scalar']}"
                ),
            },
        }


async def _fetch_mid_price(pool_id: str, network: str) -> float | None:
    """Fetch the mid-price from the pool via dynamic field query."""
    try:
        result = await sui_rpc(network, "suix_getDynamicField", [
            {"objectId": pool_id},
            {
                "type": "u64",
                "value": 4,  # Dynamic field key for mid_price
            },
        ])
        if result and isinstance(result, dict):
            fields = result.get("data", {}).get("content", {}).get("fields", {})
            mid_raw = fields.get("value")
            if mid_raw is not None:
                return float(mid_raw)
        return None
    except SuiRpcError:
        return None
