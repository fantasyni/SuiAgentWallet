"""Deepbook v3 trading tools.

Three tools for the agent's trading lifecycle:

    PlaceGridOrdersTool  — Batch-place limit orders (grid strategy entry)
    CancelOrderTool      — Cancel a single open order by client_order_id
    GetOpenOrdersTool    — List filled & unfilled orders for a BalanceManager

All write operations require the agent to hold a valid delegation.
The delegation's ``spend()`` entry-point is called atomically in the same
PTB as the order placement.  A new BalanceManager is created if none is
provided, and funds are deposited (delegation + wallet supplement) before
placing orders.
"""

from __future__ import annotations

import hashlib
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
from suiagent.tools.sui.guardian import assess_grid_orders, report_to_dict

FLOAT_SCALAR = 1_000_000_000

# ── Pool metadata ────────────────────────────────────────────────────
# Maps pool_key → coin types, scalars, and on-chain pool book params.
# Scalars are the on-chain coin decimals (e.g. SUI=9, DBUSDC=6).
# Raw params are queried from the pool via devInspect.


def _make_pool_meta(
    base_type: str,
    quote_type: str,
    base_scalar: int,
    quote_scalar: int,
    tick_size_raw: int,
    lot_size_raw: int,
    min_size_raw: int,
) -> dict[str, Any]:
    """Build a pool metadata entry with derived human-readable values."""
    tick_size_human = (tick_size_raw * base_scalar) / quote_scalar / FLOAT_SCALAR
    lot_size_human = lot_size_raw / base_scalar
    min_size_human = min_size_raw / base_scalar
    return {
        "base_type": base_type,
        "quote_type": quote_type,
        "base_scalar": base_scalar,
        "quote_scalar": quote_scalar,
        "tick_size_raw": tick_size_raw,
        "lot_size_raw": lot_size_raw,
        "min_size_raw": min_size_raw,
        "tick_size": tick_size_human,
        "lot_size": lot_size_human,
        "min_size": min_size_human,
    }


_POOL_META: dict[str, dict[str, dict[str, Any]]] = {
    "testnet": {
        "SUI_DBUSDC": _make_pool_meta(
            base_type="0x2::sui::SUI",
            quote_type="0xf7152c05930480cd740d7311b5b8b45c6f488e3a53a11c3f74a6fac36a52e0d7::DBUSDC::DBUSDC",
            base_scalar=1_000_000_000,
            quote_scalar=1_000_000,
            tick_size_raw=10,
            lot_size_raw=100_000_000,
            min_size_raw=1_000_000_000,
        ),
        "DEEP_SUI": _make_pool_meta(
            base_type="0x36dbef866a1d62bf7328989a10fb2f07d769f4ee587c0de4a0a256e57e0a58a8::deep::DEEP",
            quote_type="0x2::sui::SUI",
            base_scalar=1_000_000,
            quote_scalar=1_000_000_000,
            tick_size_raw=10,
            lot_size_raw=100_000,
            min_size_raw=1_000_000,
        ),
    },
    "mainnet": {
        "SUI_USDC": _make_pool_meta(
            base_type="0x2::sui::SUI",
            quote_type="0xdba34672e30cb065b1f93e3ab55318768fd6fef66c15942c9f7cb846e2f900e7::usdc::USDC",
            base_scalar=1_000_000_000,
            quote_scalar=1_000_000,
            tick_size_raw=10,
            lot_size_raw=100_000_000,
            min_size_raw=1_000_000_000,
        ),
    },
}


def _get_pool_meta(network: str, pool_key: str) -> dict[str, Any] | None:
    """Look up pool metadata for the given network, falling back to testnet."""
    meta = _POOL_META.get(network, {}) or _POOL_META.get("testnet", {})
    return meta.get(pool_key)

MAX_TIMESTAMP = 1844674407370955161


def _short_coin(t: str) -> str:
    """Extract the short coin name from a full Move type path."""
    parts = t.split("::")
    return parts[-1] if parts else t


def _client_order_id_to_u64(cid: str) -> int:
    """Convert a descriptive client_order_id string to a deterministic u64."""
    h = hashlib.sha256(cid.encode()).digest()
    return int.from_bytes(h[:8], "big")
FEE_BUFFER_RATIO = 0.002  # 0.2% buffer over order quantity to cover maker fees


# ── helpers ──────────────────────────────────────────────────────────


def _validate_pool_key(pool_key: str, network: str) -> tuple[str, dict[str, Any]]:
    """Return (pool_id, pool_meta) or raise."""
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
    return pool_id, meta


def _validate_side(side: str) -> bool:
    """Return True for bid (buy), False for ask (sell)."""
    s = side.lower()
    if s in ("bid", "buy"):
        return True
    if s in ("ask", "sell"):
        return False
    raise NonRetryableToolError(
        f"Unknown side '{side}'. Use 'bid'/'buy' or 'ask'/'sell'."
    )


def _convert_price(human_price: float, quote_scalar: int, base_scalar: int) -> int:
    """Convert a human-readable price to raw on-chain tick value.

    human_price is in quote-units per base-unit (e.g. DBUSDC per SUI).
    The on-chain price is an integer tick count; each tick is stored as
    tick_size_raw * base_scalar / quote_scalar / FLOAT_SCALAR.
    """
    return round(human_price * quote_scalar * FLOAT_SCALAR / base_scalar)


def _convert_quantity(human_qty: float, base_scalar: int) -> int:
    """Convert human quantity (whole base tokens) to raw MIST units."""
    return round(human_qty * base_scalar)


# ═════════════════════════════════════════════════════════════════════
# PlaceGridOrdersTool
# ═════════════════════════════════════════════════════════════════════


class PlaceGridOrdersTool(BaseTool):
    name = "place_grid_orders"
    aliases = ["batch_place_orders", "grid_orders", "place_limit_orders"]
    description = (
        "Place multiple limit orders on Deepbook v3 in a single transaction. "
        "All orders share the same BalanceManager (created if not provided). "
        "Each order specifies side (bid/ask), price, quantity, and an "
        "optional client_order_id for tracking. "
        "Use this to implement grid, DCA, or ladder strategies. "
        "IMPORTANT: Call check_delegation first to confirm you have "
        "sufficient allowance, and get_pool_info to determine prices. "
        "This tool returns a PTB that is AUTO-EXECUTED by the frontend. "
        "Do NOT tell the user to approve or sign — execution is automatic "
        "via zkLogin. After calling this tool, wait for the execution "
        "result confirmation before reporting results. "
        "The result includes summary.balance_manager_id — save this ID; "
        "you will need it for withdraw_settled, cancel_order, and "
        "get_open_orders. It is NOT a delegation ID."
    )
    category = ToolCategory.SUI
    is_concurrency_safe = False
    is_destructive = True
    timeout_sec = 60

    search_hint = "grid order batch limit Deepbook buy sell SUI USDC DCA ladder"

    @property
    def parameters(self) -> dict[str, Any]:
        return {
            "type": "object",
            "properties": {
                "pool_key": {
                    "type": "string",
                    "description": "Pool identifier, e.g. 'SUI_DBUSDC', 'SUI_USDC'",
                },
                "balance_manager_id": {
                    "type": "string",
                    "description": (
                        "Optional existing BalanceManager object ID. "
                        "If omitted, a new BalanceManager is created in the PTB."
                    ),
                },
                "delegation_object_id": {
                    "type": "string",
                    "description": (
                        "The Delegation shared object ID. The delegation's "
                        "spend() entry-point is called to source base tokens "
                        "within the on-chain allowance."
                    ),
                },
                "delegation_amount": {
                    "type": "number",
                    "description": (
                        "Amount of base token to source from the delegation (in whole units). "
                        "The remainder needed (order qty + fee buffer) comes from the wallet."
                    ),
                },
                "orders": {
                    "type": "array",
                    "description": "List of limit orders to place",
                    "minItems": 1,
                    "maxItems": 20,
                    "items": {
                        "type": "object",
                        "properties": {
                            "side": {
                                "type": "string",
                                "enum": ["bid", "ask"],
                                "description": "bid = buy base, ask = sell base",
                            },
                            "price": {
                                "type": "number",
                                "description": (
                                    "Limit price in quote-units per base-unit "
                                    "(e.g. DBUSDC per SUI for SUI_DBUSDC pool)"
                                ),
                            },
                            "quantity": {
                                "type": "number",
                                "description": "Quantity of base token in whole units (e.g. 1.0 = 1 SUI)",
                            },
                            "client_order_id": {
                                "type": "string",
                                "description": (
                                    "Unique client-specified order ID for tracking. "
                                    "Use descriptive names like 'grid_buy_1_118'."
                                ),
                            },
                        },
                        "required": ["side", "price", "quantity", "client_order_id"],
                    },
                },
            },
            "required": [
                "pool_key",
                "delegation_object_id",
                "delegation_amount",
                "orders",
            ],
        }

    async def execute(self, params: dict[str, Any], _context: ToolContext) -> Any:
        network = params.get("network", "testnet")
        pool_key = params["pool_key"]
        bm_id = params.get("balance_manager_id")
        delegation_id = params["delegation_object_id"]
        delegation_amount_human = float(params["delegation_amount"])
        orders = params["orders"]

        pool_id, meta = _validate_pool_key(pool_key, network)
        base_type = meta["base_type"]
        quote_type = meta["quote_type"]
        base_scalar = meta["base_scalar"]
        quote_scalar = meta["quote_scalar"]

        # Validate delegation: type match, active, sufficient balance
        try:
            deleg_obj = await sui_rpc(network, "sui_getObject", [
                delegation_id,
                {"showType": True, "showContent": True},
            ])
        except SuiRpcError:
            raise NonRetryableToolError(
                f"Delegation {delegation_id} not found on-chain. "
                f"It may have been deleted or the ID is incorrect."
            )

        deleg_data = deleg_obj.get("data", {}) if isinstance(deleg_obj, dict) else {}
        deleg_type_full = deleg_data.get("type", "")
        deleg_token = extract_type_arg(deleg_type_full)
        deleg_content = deleg_data.get("content", {}) if isinstance(deleg_data, dict) else {}
        deleg_fields = deleg_content.get("fields", {}) if isinstance(deleg_content, dict) else {}

        # ── Check token type + side consistency ──
        if deleg_token and deleg_token != base_type and deleg_token != quote_type:
            raise NonRetryableToolError(
                f"Delegation {delegation_id} holds '{deleg_token}', but pool "
                f"'{pool_key}' trades base='{base_type}', quote='{quote_type}'. "
                f"The delegation token must match either base or quote."
            )

        # ── Check delegation is active ──
        revoked = bool(deleg_fields.get("revoked", False))
        if revoked:
            raise NonRetryableToolError(
                f"Delegation {delegation_id} has been revoked. "
                f"It can no longer be used for spending. "
                f"Create a new delegation with create_delegation."
            )

        now_ms = int(time.time() * 1000)
        expires_at_ms = int(deleg_fields.get("expires_at_ms", 0))
        if expires_at_ms > 0 and now_ms >= expires_at_ms:
            raise NonRetryableToolError(
                f"Delegation {delegation_id} expired at "
                f"{time.strftime('%Y-%m-%d %H:%M:%S', time.localtime(expires_at_ms / 1000))}. "
                f"Create a new delegation with create_delegation."
            )

        # ── Check delegation has sufficient balance and allowance ──
        balance_raw = int(deleg_fields.get("balance", 0))
        max_amount = int(deleg_fields.get("max_amount", 0))
        spent_amount = int(deleg_fields.get("spent_amount", 0))
        remaining_allowance = max_amount - spent_amount

        if balance_raw <= 0:
            raise NonRetryableToolError(
                f"Delegation {delegation_id} has zero balance. "
                f"It has already been fully spent or withdrawn. "
                f"Create a new delegation with create_delegation or top up an existing one."
            )

        if remaining_allowance <= 0:
            raise NonRetryableToolError(
                f"Delegation {delegation_id} has reached its lifetime cap "
                f"(max_amount={max_amount}, spent={spent_amount}). "
                f"Ask the owner to call extend_cap or create a new delegation."
            )

        # Determine which scalar to use for delegation amounts.
        # If delegation holds the pool's quote token, amounts are in quote_scalar;
        # otherwise (base match or unknown) use base_scalar.
        deleg_is_quote = bool(deleg_token and deleg_token == quote_type)
        deleg_scalar = quote_scalar if deleg_is_quote else base_scalar

        # Validate and convert each order
        validated: list[dict[str, Any]] = []
        total_raw_qty = 0
        total_raw_quote_needed = 0  # for BID orders when delegation holds quote
        for i, o in enumerate(orders):
            side = o["side"]
            price = float(o["price"])
            qty = float(o["quantity"])
            cid = str(o.get("client_order_id", f"order_{i}"))

            if price <= 0:
                raise NonRetryableToolError(f"Order {i}: price must be > 0, got {price}")
            if qty <= 0:
                raise NonRetryableToolError(f"Order {i}: quantity must be > 0, got {qty}")

            is_bid = _validate_side(side)
            raw_price = _convert_price(price, quote_scalar, base_scalar)
            raw_qty = _convert_quantity(qty, base_scalar)

            validated.append({
                "side": "bid" if is_bid else "ask",
                "is_bid": is_bid,
                "price_human": price,
                "quantity_human": qty,
                "price_raw": raw_price,
                "quantity_raw": raw_qty,
                "client_order_id": cid,
            })
            total_raw_qty += raw_qty
            if is_bid:
                # BID needs quote = human_qty × human_price × quote_scalar
                total_raw_quote_needed += round(qty * price * quote_scalar)
            else:
                # ASK needs base = human_qty × base_scalar (already in raw_qty)
                total_raw_quote_needed += raw_qty

        # Enforce side consistency: SUI delegation → BID only; DEEP delegation → ASK only
        for o in validated:
            is_bid = o["is_bid"]
            if deleg_token == quote_type and not is_bid:
                raise NonRetryableToolError(
                    f"Delegation holds {deleg_token} (quote). You can only BID "
                    f"(buy base {base_type}) — not ASK (sell base). "
                    f"Set is_bid: true for all orders."
                )
            if deleg_token == base_type and is_bid:
                raise NonRetryableToolError(
                    f"Delegation holds {deleg_token} (base). You can only ASK "
                    f"(sell base {base_type}) — not BID (buy base). "
                    f"Set is_bid: false for all orders."
                )

        # Calculate deposit amounts in the delegation's token units
        if deleg_is_quote:
            # Delegation holds quote token (e.g. SUI on DEEP_SUI pool).
            # For BID orders, BM needs quote → deposit in quote units.
            # For ASK orders, BM needs base — but delegation holds quote, so ASK
            # can't be funded from delegation alone; require wallet supplement.
            deposit_needed_raw = total_raw_quote_needed
        else:
            # Delegation holds base token (matching pool base).
            # Original behavior: deposit in base units.
            deposit_needed_raw = total_raw_qty

        total_deposit_raw = int(deposit_needed_raw * (1 + FEE_BUFFER_RATIO))
        delegation_raw = _convert_quantity(delegation_amount_human, deleg_scalar)
        wallet_supplement_raw = max(0, total_deposit_raw - delegation_raw)

        if delegation_raw > balance_raw:
            raise NonRetryableToolError(
                f"Delegation {delegation_id} has insufficient balance "
                f"(need {delegation_raw}, have {balance_raw}). "
                f"Reduce delegation_amount to at most "
                f"{_fmt_amount(balance_raw, deleg_scalar)} or top up the delegation."
            )
        if deposit_needed_raw > delegation_raw + wallet_supplement_raw:
            raise NonRetryableToolError(
                f"Total order cost ({deposit_needed_raw} raw) exceeds available "
                f"funds: delegation {delegation_raw} + supplement {wallet_supplement_raw}. "
                f"Reduce order quantities or increase delegation_amount."
            )

        if delegation_raw > remaining_allowance:
            raise NonRetryableToolError(
                f"Delegation {delegation_id} would exceed its lifetime cap "
                f"(need {delegation_raw}, remaining allowance {remaining_allowance}). "
                f"Reduce delegation_amount, or ask the owner to call extend_cap."
            )

        summary = {
            "pool_key": pool_key,
            "pool_id": pool_id,
            "base_type": base_type,
            "quote_type": quote_type,
            **({"balance_manager_id": bm_id} if bm_id else {}),
            "delegation_id": delegation_id,
            "delegation_amount": f"{delegation_amount_human} ({delegation_raw} raw)",
            "wallet_supplement": f"{wallet_supplement_raw} raw",
            "total_deposit": f"{total_deposit_raw} raw",
            "order_count": len(validated),
            "total_quantity": f"{total_raw_qty} raw",
            "fee_buffer": f"{FEE_BUFFER_RATIO * 100:.1f}%",
            "pay_with_deep": False,
        }

        # ── Build PTB ──
        ptb = _build_ptb_sequence(
            delegation_id=delegation_id,
            deleg_token=deleg_token or base_type,
            pool_id=pool_id,
            bm_id=bm_id,
            base_type=base_type,
            quote_type=quote_type,
            orders=validated,
            delegation_raw=delegation_raw,
            wallet_supplement_raw=wallet_supplement_raw,
            network=network,
        )

        # ── Guardian risk assessment ──
        guardian_report = await assess_grid_orders(
            network=network,
            pool_key=pool_key,
            pool_id=pool_id,
            delegation_id=delegation_id,
            order_count=len(validated),
            total_quantity_human=total_raw_qty / base_scalar,
            delegation_amount_human=delegation_amount_human,
            balance_raw=balance_raw,
            max_amount=max_amount,
            spent_amount=spent_amount,
            expires_at_ms=expires_at_ms,
            delegation_amount_raw=delegation_raw,
            instruction_count=len(ptb["instructions"]),
            token_label=_short_coin(deleg_token or base_type),
            base_scalar=base_scalar,
            query_onchain=True,
        )

        return {
            "status": "prepared",
            "action": "place_grid_orders",
            "summary": summary,
            "orders": [
                {
                    "client_order_id": o["client_order_id"],
                    "side": o["side"],
                    "price_human": o["price_human"],
                    "quantity_human": o["quantity_human"],
                    "price_raw": o["price_raw"],
                    "quantity_raw": o["quantity_raw"],
                }
                for o in validated
            ],
            "ptb_instructions": ptb,
            "guardian": report_to_dict(guardian_report),
        }


def _build_ptb_sequence(
    delegation_id: str,
    deleg_token: str,
    pool_id: str,
    bm_id: str | None,
    base_type: str,
    quote_type: str,
    orders: list[dict[str, Any]],
    delegation_raw: int,
    wallet_supplement_raw: int,
    network: str = "testnet",
) -> dict[str, Any]:
    """Build the complete PTB instruction sequence.

    The sequence mirrors the working pattern from test_delegation_full.mjs:

        0. delegation::spend → Coin<BASE>
        1. splitCoins(gas, [wallet_supplement]) → Coin<BASE>   [if supplement > 0]
        2. balance_manager::new → BalanceManager                [if no existing BM]
        3. balance_manager::deposit<BASE>(bm, deleg_coin)
        4. balance_manager::deposit<BASE>(bm, wallet_coin)     [if supplement > 0]
        5. balance_manager::generate_proof_as_owner(bm) → TradeProof
        6. pool::place_limit_order<BASE,QUOTE>(pool, bm, proof, ...)   [per order]
        7-N. repeat 5-6 for remaining orders
        N+1. transfer::public_share_object(bm)                  [if new BM]

    Result references use {"kind": "result", "index": N} to refer to the
    Nth instruction's return value.
    """
    insts: list[dict[str, Any]] = []
    create_bm = bm_id is None
    dp_pkg = get_deepbook_package(network)

    # Track the index of the BM-create instruction (set after it's pushed)
    _bm_create_index: int | None = None

    def _bm_ref():
        """Reference to the BalanceManager (existing object or result)."""
        if create_bm:
            return {"kind": "result", "index": _bm_create_index}
        return {"kind": "object", "id": bm_id}

    # ── Step 0: delegation::spend ──
    insts.append({
        "kind": "moveCall",
        "label": "delegation_spend",
        "target": f"{DELEGATION_PACKAGE_ID}::delegation::spend",
        "typeArguments": [deleg_token],
        "arguments": [
            {"kind": "object", "id": delegation_id, "object_kind": "shared"},
            {"kind": "pure", "type": "u64", "value": str(delegation_raw)},
            {"kind": "pure", "type": "address", "value": dp_pkg},
            {"kind": "object", "id": "0x6", "object_kind": "shared"},  # Clock
        ],
    })
    deleg_result_ref = {"kind": "result", "index": 0}

    # ── Step 1: wallet supplement (if needed) ──
    wallet_ref = None
    if wallet_supplement_raw > 0:
        insts.append({
            "kind": "splitCoins",
            "label": "wallet_supplement",
            "arguments": [
                {"kind": "gasCoin"},
                {"kind": "pure", "type": "u64", "value": str(wallet_supplement_raw)},
            ],
        })
        wallet_ref = {"kind": "result", "index": len(insts) - 1}

    # ── Step 2: create BalanceManager (if no existing one) ──
    if create_bm:
        _bm_create_index = len(insts)
        insts.append({
            "kind": "moveCall",
            "label": "create_balance_manager",
            "target": f"{dp_pkg}::balance_manager::new",
            "arguments": [],
        })

    # ── Step 3: deposit delegation coin into BM ──
    insts.append({
        "kind": "moveCall",
        "label": "deposit_delegation",
        "target": f"{dp_pkg}::balance_manager::deposit",
        "typeArguments": [deleg_token],
        "arguments": [_bm_ref(), deleg_result_ref],
    })

    # ── Step 4: deposit wallet supplement into BM ──
    if wallet_supplement_raw > 0 and wallet_ref is not None:
        insts.append({
            "kind": "moveCall",
            "label": "deposit_wallet",
            "target": f"{dp_pkg}::balance_manager::deposit",
            "typeArguments": ["0x2::sui::SUI"],
            "arguments": [_bm_ref(), wallet_ref],
        })

    # ── Steps 5-N: generate_proof + place_limit_order per order ──
    common_args_base = {
        "pool": {"kind": "object", "id": pool_id},
        "orderType": 0,        # NO_RESTRICTION
        "selfMatch": 0,        # SELF_MATCHING_ALLOWED
        "payWithDeep": False,  # pay fees in base token, not DEEP
        "expiration": str(MAX_TIMESTAMP),
        "clock": {"kind": "object", "id": "0x6", "object_kind": "shared"},
    }

    for o in orders:
        # generate_proof_as_owner
        insts.append({
            "kind": "moveCall",
            "label": f"generate_proof_{o['client_order_id']}",
            "target": f"{dp_pkg}::balance_manager::generate_proof_as_owner",
            "arguments": [_bm_ref()],
        })
        proof_ref = {"kind": "result", "index": len(insts) - 1}

        # place_limit_order
        insts.append({
            "kind": "moveCall",
            "label": f"place_order_{o['client_order_id']}",
            "target": f"{dp_pkg}::pool::place_limit_order",
            "typeArguments": [base_type, quote_type],
            "arguments": [
                common_args_base["pool"],
                _bm_ref(),
                proof_ref,
                {"kind": "pure", "type": "u64", "value": str(_client_order_id_to_u64(o["client_order_id"]))},
                {"kind": "pure", "type": "u8", "value": str(common_args_base["orderType"])},
                {"kind": "pure", "type": "u8", "value": str(common_args_base["selfMatch"])},
                {"kind": "pure", "type": "u64", "value": str(o["price_raw"])},
                {"kind": "pure", "type": "u64", "value": str(o["quantity_raw"])},
                {"kind": "pure", "type": "bool", "value": "true" if o["is_bid"] else "false"},
                {"kind": "pure", "type": "bool", "value": "true" if common_args_base["payWithDeep"] else "false"},
                {"kind": "pure", "type": "u64", "value": common_args_base["expiration"]},
                common_args_base["clock"],
            ],
        })

    # ── Withdraw settled tokens to sender ──
    # withdraw_all only withdraws FREE balance (unlocked by fills); it does
    # NOT cancel or affect open orders. Filled orders settle automatically
    # into the BM and are withdrawn here in the same PTB.
    insts.append({
        "kind": "moveCall",
        "label": "withdraw_base",
        "target": f"{dp_pkg}::balance_manager::withdraw_all",
        "typeArguments": [base_type],
        "arguments": [_bm_ref()],
    })
    base_out_ref = {"kind": "result", "index": len(insts) - 1}
    insts.append({
        "kind": "moveCall",
        "label": "withdraw_quote",
        "target": f"{dp_pkg}::balance_manager::withdraw_all",
        "typeArguments": [quote_type],
        "arguments": [_bm_ref()],
    })
    quote_out_ref = {"kind": "result", "index": len(insts) - 1}
    insts.append({
        "kind": "transferObjects",
        "label": "transfer_to_sender",
        "arguments": [
            base_out_ref,
            quote_out_ref,
            {"kind": "pure", "type": "address", "value": "$sender"},
        ],
    })

    # ── Final step: share BM (only if newly created) ──
    if create_bm:
        insts.append({
            "kind": "moveCall",
            "label": "share_balance_manager",
            "target": "0x2::transfer::public_share_object",
            "typeArguments": [f"{dp_pkg}::balance_manager::BalanceManager"],
            "arguments": [_bm_ref()],
        })

    return {
        "_schema": "1.0",
        "_note": (
            "Execute this sequence with a Sui Transaction builder. "
            '{"kind": "result", "index": N} references the return value '
            'of instruction N. {"kind": "gasCoin"} references the gas coin. '
            "Each order: generate_proof_as_owner → pool::place_limit_order. "
            "payWithDeep=false — fees paid in base token, no DEEP needed. "
            "Deposit must exceed total order qty to cover maker fees "
            f"(buffer: {FEE_BUFFER_RATIO * 100:.1f}%)."
        ),
        "instructions": insts,
    }


# ═════════════════════════════════════════════════════════════════════
# CancelOrderTool
# ═════════════════════════════════════════════════════════════════════


class CancelOrderTool(BaseTool):
    name = "cancel_order"
    aliases = ["cancel_limit_order", "remove_order"]
    description = (
        "Cancel ALL open orders for a BalanceManager. "
        "Just pass pool_key + balance_manager_id — order IDs are "
        "auto-resolved from local DB + on-chain. "
        "Do NOT call get_open_orders or find_trading_context first. "
        "One call. After cancellation, auto-withdraws funds to wallet."
    )
    category = ToolCategory.SUI
    is_destructive = True
    timeout_sec = 30

    search_hint = "cancel order Deepbook remove limit batch"

    @property
    def parameters(self) -> dict[str, Any]:
        return {
            "type": "object",
            "properties": {
                "pool_key": {"type": "string"},
                "balance_manager_id": {"type": "string"},
                "order_id": {
                    "type": "string",
                    "description": "Single on-chain order ID (u128) to cancel. "
                                   "Obtained from get_open_orders or OrderPlaced event.",
                },
                "order_ids": {
                    "type": "array",
                    "items": {"type": "string"},
                    "description": "Batch-cancel multiple on-chain order IDs atomically.",
                },
            },
            "required": ["pool_key", "balance_manager_id"],
        }

    async def execute(self, params: dict[str, Any], _context: ToolContext) -> Any:
        network = params.get("network", "testnet")
        pool_key = params["pool_key"]
        bm_id = params["balance_manager_id"]
        order_id = params.get("order_id")
        order_ids = params.get("order_ids")

        ids_to_cancel: list[str] = []
        if order_ids:
            ids_to_cancel.extend(str(oid) for oid in order_ids)
        if order_id and str(order_id) not in ids_to_cancel:
            ids_to_cancel.append(str(order_id))
        # Auto-resolve from saved order records if no IDs provided
        if not ids_to_cancel and _context.db:
            from sqlmodel import select as _s_select
            from suiagent.services.database.models.order_record import OrderRecord
            stmt = _s_select(OrderRecord.order_id).where(
                OrderRecord.balance_manager_id == bm_id,
                OrderRecord.status == "open",
            )
            row_result = await _context.db.execute(stmt)
            for row in row_result.all():
                ids_to_cancel.append(str(row[0]))
        # Fallback: on-chain lookup via BM dynamic fields
        if not ids_to_cancel:
            try:
                bm_obj = await sui_rpc(network, "sui_getObject", [
                    bm_id, {"showContent": True},
                ])
                content = bm_obj.get("data", {}).get("content", {}) if isinstance(bm_obj, dict) else {}
                bm_fields = content.get("fields", {}) if isinstance(content, dict) else {}
                for key in ("open_orders", "open_order_ids", "orders"):
                    raw = bm_fields.get(key)
                    if raw and isinstance(raw, list):
                        ids_to_cancel.extend(str(oid) for oid in raw)
                        break
                if not ids_to_cancel:
                    dfs = await sui_rpc(network, "suix_getDynamicFields", [bm_id, None, 20])
                    df_list = dfs.get("data", []) if isinstance(dfs, dict) else []
                    for df in df_list:
                        df_obj_id = df.get("objectId", "")
                        if df_obj_id:
                            try:
                                df_obj = await sui_rpc(network, "sui_getObject", [
                                    df_obj_id, {"showContent": True},
                                ])
                                df_content = df_obj.get("data", {}).get("content", {}) if isinstance(df_obj, dict) else {}
                                df_fields = df_content.get("fields", {}) if isinstance(df_content, dict) else {}
                                for key in ("open_orders", "open_order_ids", "orders"):
                                    raw = df_fields.get(key)
                                    if raw and isinstance(raw, list):
                                        ids_to_cancel.extend(str(oid) for oid in raw)
                                        break
                            except SuiRpcError:
                                pass
            except SuiRpcError:
                pass

        # 4. Last resort: query place_grid_orders chain_interactions for tx
        # events containing OrderPlaced events for this BM
        if not ids_to_cancel and _context.db:
            try:
                from sqlmodel import select as _s
                from suiagent.services.database.models.chain_interaction import ChainInteraction
                cstmt = _s(ChainInteraction.tx_digest).where(
                    ChainInteraction.tool_name == "place_grid_orders",
                    ChainInteraction.tx_digest != None,
                ).order_by(ChainInteraction.created_at.desc()).limit(3)
                cr = await _context.db.execute(cstmt)
                for (tx_digest,) in cr.all():
                    if not tx_digest:
                        continue
                    try:
                        tx = await sui_rpc(network, "sui_getTransactionBlock", [
                            tx_digest, {"showEvents": True},
                        ])
                        for evt in (tx.get("events", []) if isinstance(tx, dict) else []):
                            pj = evt.get("parsedJson", {}) if isinstance(evt, dict) else {}
                            if isinstance(pj, dict) and pj.get("balance_manager_id") == bm_id:
                                oid = pj.get("order_id")
                                if oid:
                                    ids_to_cancel.append(str(oid))
                    except SuiRpcError:
                        pass
            except Exception:
                pass

        if not ids_to_cancel:
            raise NonRetryableToolError(
                "No open orders found for this BM (checked DB, chain, and tx events). "
                "The order may have already been filled or cancelled."
            )

        pool_id, meta = _validate_pool_key(pool_key, network)
        base_type = meta["base_type"]
        quote_type = meta["quote_type"]
        dp_pkg = get_deepbook_package(network)

        # Validate BM object — must be a BalanceManager, not a Delegation
        # or dynamic field. Fetch it on-chain and check the type.
        try:
            bm_obj = await sui_rpc(network, "sui_getObject", [bm_id, {"showType": True}])
        except SuiRpcError:
            raise NonRetryableToolError(f"Object {bm_id[:12]}... not found on-chain.")
        obj_type = bm_obj.get("data", {}).get("type", "") if isinstance(bm_obj, dict) else ""
        if "balance_manager::BalanceManager" not in obj_type:
            raise NonRetryableToolError(
                f"Object {bm_id[:12]}... is not a BalanceManager (type: {obj_type[:80]}...). "
                f"Did you pass a Delegation or order ID? Use the BM ID from "
                f"get_open_orders or place_grid_orders result."
            )

        # Build PTB: generate_proof → cancel each order
        instructions: list[dict[str, Any]] = [
            {
                "kind": "moveCall",
                "label": "generate_proof",
                "target": f"{dp_pkg}::balance_manager::generate_proof_as_owner",
                "arguments": [{"kind": "object", "id": bm_id}],
            },
        ]
        proof_ref = {"kind": "result", "index": 0}

        for i, oid in enumerate(ids_to_cancel):
            instructions.append({
                "kind": "moveCall",
                "label": f"cancel_order_{i}",
                "target": f"{dp_pkg}::pool::cancel_order",
                "typeArguments": [base_type, quote_type],
                "arguments": [
                    {"kind": "object", "id": pool_id},
                    {"kind": "object", "id": bm_id},
                    proof_ref,
                    {"kind": "pure", "type": "u128", "value": oid},
                    {"kind": "object", "id": "0x6", "object_kind": "shared"},
                ],
            })

        # ── After cancellation, withdraw freed balance ──
        inst_idx = len(instructions)
        instructions.append({
            "kind": "moveCall",
            "label": "withdraw_base",
            "target": f"{dp_pkg}::balance_manager::withdraw_all",
            "typeArguments": [base_type],
            "arguments": [{"kind": "object", "id": bm_id}],
        })
        instructions.append({
            "kind": "moveCall",
            "label": "withdraw_quote",
            "target": f"{dp_pkg}::balance_manager::withdraw_all",
            "typeArguments": [quote_type],
            "arguments": [{"kind": "object", "id": bm_id}],
        })
        instructions.append({
            "kind": "transferObjects",
            "label": "transfer_to_sender",
            "arguments": [
                {"kind": "result", "index": inst_idx},
                {"kind": "result", "index": inst_idx + 1},
                {"kind": "pure", "type": "address", "value": "$sender"},
            ],
        })

        # Look up delegation_id for chain-interaction linking.
        # Check order_records first, then chain_interactions as fallback.
        delegation_id: str | None = None
        if ids_to_cancel and _context.db:
            try:
                from sqlmodel import select as _s_select
                from suiagent.services.database.models.order_record import OrderRecord
                from suiagent.services.database.models.chain_interaction import ChainInteraction
                # Try order_records
                stmt = _s_select(OrderRecord.delegation_id).where(
                    OrderRecord.order_id == ids_to_cancel[0],
                    OrderRecord.delegation_id != "",
                ).limit(1)
                row_result = await _context.db.execute(stmt)
                row = row_result.first()
                delegation_id = row[0] if row and row[0] else None
                # Fallback: chain_interactions
                if not delegation_id:
                    cstmt = _s_select(ChainInteraction.delegation_object_id).where(
                        ChainInteraction.tool_name == "place_grid_orders",
                        ChainInteraction.delegation_object_id != None,
                    ).order_by(ChainInteraction.created_at.desc()).limit(1)
                    cresult = await _context.db.execute(cstmt)
                    crow = cresult.first()
                    delegation_id = crow[0] if crow and crow[0] else None
            except Exception:
                pass

        return {
            "status": "prepared",
            "action": "cancel_order",
            "order_id": ids_to_cancel[0] if ids_to_cancel else None,
            "summary": {
                "pool_key": pool_key,
                "pool_id": pool_id,
                "balance_manager_id": bm_id,
                "order_ids": ids_to_cancel,
                "count": len(ids_to_cancel),
                **({"delegation_id": delegation_id} if delegation_id else {}),
            },
            "ptb_instructions": {
                "_schema": "1.0",
                "_note": (
                    f"Cancel {len(ids_to_cancel)} order(s) + withdraw to wallet. "
                    "Step 0 generates a TradeProof. "
                    f"Steps 1-{len(ids_to_cancel)} cancel each on-chain order. "
                    "Then withdraw_all for both tokens + transfer back to sender."
                ),
                "instructions": instructions,
            },
        }


# ═════════════════════════════════════════════════════════════════════
# GetOpenOrdersTool
# ═════════════════════════════════════════════════════════════════════


class GetOpenOrdersTool(BaseTool):
    name = "get_open_orders"
    aliases = ["list_orders", "check_orders", "get_orders", "query_orders"]
    description = (
        "List open and completed orders for a BalanceManager on a given "
        "Deepbook pool. Batch-queries each order on-chain and returns "
        "structured data: order ID, client order ID, side, price, quantity, "
        "filled quantity, status, and expiration. "
        "Use this to monitor grid strategy progress, find order IDs for "
        "cancellation, and decide when to adjust levels."
    )
    category = ToolCategory.SUI
    is_read_only = True
    timeout_sec = 30

    search_hint = "open orders filled Deepbook balance manager status list"

    @property
    def parameters(self) -> dict[str, Any]:
        return {
            "type": "object",
            "properties": {
                "pool_key": {"type": "string"},
                "balance_manager_id": {"type": "string"},
            },
            "required": ["pool_key", "balance_manager_id"],
        }

    async def execute(self, params: dict[str, Any], context: ToolContext) -> Any:
        network = params.get("network", "testnet")
        pool_key = params["pool_key"]
        bm_id = params["balance_manager_id"]

        pool_id, meta = _validate_pool_key(pool_key, network)
        base_scalar = meta["base_scalar"]
        quote_scalar = meta["quote_scalar"]

        # Fetch BalanceManager
        try:
            bm_obj = await sui_rpc(network, "sui_getObject", [
                bm_id,
                {"showContent": True},
            ])
        except SuiRpcError:
            return {"error": f"BalanceManager {bm_id} not found", "balance_manager_id": bm_id}

        content = bm_obj.get("data", {}).get("content", {}) if isinstance(bm_obj, dict) else {}
        bm_fields = content.get("fields", {}) if isinstance(content, dict) else {}
        if not bm_fields:
            return {"error": "BalanceManager has no fields", "balance_manager_id": bm_id}

        # Collect order IDs from open_orders and completed_orders (or similar field names)
        open_ids: list[str] = []
        filled_ids: list[str] = []

        for key in ("open_orders", "open_order_ids", "orders"):
            raw = bm_fields.get(key)
            if raw and isinstance(raw, list):
                open_ids.extend(str(oid) for oid in raw)
                break

        for key in ("filled_orders", "completed_orders", "completed_order_ids"):
            raw = bm_fields.get(key)
            if raw and isinstance(raw, list):
                filled_ids.extend(str(oid) for oid in raw)
                break

        # If no order IDs in BM top-level fields, check the Account dynamic field
        if not open_ids and not filled_ids:
            try:
                dfs = await sui_rpc(network, "suix_getDynamicFields", [
                    bm_id, None, 20,
                ])
                df_list = dfs.get("data", []) if isinstance(dfs, dict) else []
                for df in df_list:
                    df_name = df.get("name", {}) if isinstance(df, dict) else {}
                    # Account field name is typically an ID type or hex
                    df_obj_id = df.get("objectId", "")
                    if df_obj_id:
                        try:
                            df_obj = await sui_rpc(network, "sui_getObject", [
                                df_obj_id, {"showContent": True},
                            ])
                            df_content = df_obj.get("data", {}).get("content", {}) if isinstance(df_obj, dict) else {}
                            df_fields = df_content.get("fields", {}) if isinstance(df_content, dict) else {}
                            for key in ("open_orders", "open_order_ids", "orders"):
                                raw = df_fields.get(key)
                                if raw and isinstance(raw, list):
                                    open_ids.extend(str(oid) for oid in raw)
                                    break
                            for key in ("filled_orders", "completed_orders", "completed_order_ids"):
                                raw = df_fields.get(key)
                                if raw and isinstance(raw, list):
                                    filled_ids.extend(str(oid) for oid in raw)
                                    break
                        except SuiRpcError:
                            pass
            except SuiRpcError:
                pass

        all_ids = open_ids + filled_ids[:20]  # limit filled to keep response manageable

        # Batch query each order object
        orders: list[dict[str, Any]] = []
        if all_ids:
            # Use sui_multiGetObjects for efficiency if many ids, else individual
            try:
                batch_results = await sui_rpc(network, "sui_multiGetObjects", [
                    [oid for oid in all_ids[:50]],
                    {"showContent": True},
                ])
                if isinstance(batch_results, list):
                    for i, obj in enumerate(batch_results):
                        if not isinstance(obj, dict):
                            continue
                        oid = all_ids[i] if i < len(all_ids) else ""
                        parsed = _parse_order_obj(obj, oid, base_scalar, quote_scalar)
                        if parsed:
                            orders.append(parsed)
            except SuiRpcError:
                # Fallback: query individually
                for oid in all_ids[:30]:
                    try:
                        obj = await sui_rpc(network, "sui_getObject", [
                            oid,
                            {"showContent": True},
                        ])
                        parsed = _parse_order_obj(obj, oid, base_scalar, quote_scalar)
                        if parsed:
                            orders.append(parsed)
                    except SuiRpcError:
                        continue

        # Separate open vs filled
        open_orders = [o for o in orders if o.get("status") == "open"]
        filled_orders = [o for o in orders if o.get("status") != "open"]

        return {
            "pool_key": pool_key,
            "pool_id": pool_id,
            "balance_manager_id": bm_id,
            "open_orders": open_orders,
            "filled_orders": filled_orders,
            "total_open": len(open_orders),
            "total_filled": len(filled_orders),
        }


# ═════════════════════════════════════════════════════════════════════
# WithdrawSettledTool
# ═════════════════════════════════════════════════════════════════════


class WithdrawSettledTool(BaseTool):
    name = "withdraw_settled"
    aliases = ["claim_tokens", "withdraw_from_manager", "collect"]
    description = (
        "Withdraw all tokens from a DeepBook BalanceManager to the user's wallet. "
        "Call this after trades have completed to collect base and quote tokens "
        "held in the BM. "
        "WARNING: balance_manager_id must be a BalanceManager object, NOT a "
        "delegation. Get the BM ID from the place_grid_orders result summary "
        "or from get_open_orders. "
        "IMPORTANT: This tool returns a PTB that is AUTO-EXECUTED. "
        "Do NOT tell the user to approve or sign."
    )
    category = ToolCategory.SUI
    is_destructive = True
    timeout_sec = 30

    search_hint = "withdraw claim collect settled tokens balance manager"

    @property
    def parameters(self) -> dict[str, Any]:
        return {
            "type": "object",
            "properties": {
                "pool_key": {"type": "string"},
                "balance_manager_id": {
                    "type": "string",
                    "description": "The BalanceManager object ID (NOT a delegation ID). "
                                   "Obtained from place_grid_orders result or get_open_orders.",
                },
            },
            "required": ["pool_key", "balance_manager_id"],
        }

    async def execute(self, params: dict[str, Any], _context: ToolContext) -> Any:
        network = params.get("network", "testnet")
        pool_key = params["pool_key"]
        bm_id = params["balance_manager_id"]

        pool_id, meta = _validate_pool_key(pool_key, network)
        base_type = meta["base_type"]
        quote_type = meta["quote_type"]
        dp_pkg = get_deepbook_package(network)

        # Validate BM type
        try:
            bm_obj = await sui_rpc(network, "sui_getObject", [bm_id, {"showType": True}])
        except SuiRpcError:
            raise NonRetryableToolError(f"Object {bm_id[:12]}... not found on-chain.")
        obj_type = bm_obj.get("data", {}).get("type", "") if isinstance(bm_obj, dict) else ""
        if "balance_manager::BalanceManager" not in obj_type:
            raise NonRetryableToolError(
                f"Object {bm_id[:12]}... is not a BalanceManager (type: {obj_type[:80]}...). "
                f"Use find_trading_context to get the correct BM ID from saved orders."
            )

        instructions: list[dict[str, Any]] = [
            # 1. Withdraw all base tokens from BM
            {
                "kind": "moveCall",
                "label": "withdraw_base",
                "target": f"{dp_pkg}::balance_manager::withdraw_all",
                "typeArguments": [base_type],
                "arguments": [{"kind": "object", "id": bm_id}],
            },
            # 2. Withdraw all quote tokens from BM
            {
                "kind": "moveCall",
                "label": "withdraw_quote",
                "target": f"{dp_pkg}::balance_manager::withdraw_all",
                "typeArguments": [quote_type],
                "arguments": [{"kind": "object", "id": bm_id}],
            },
            # 3. Transfer both to sender
            {
                "kind": "transferObjects",
                "label": "transfer_to_sender",
                "arguments": [
                    {"kind": "result", "index": 0},
                    {"kind": "result", "index": 1},
                    {"kind": "pure", "type": "address", "value": "$sender"},
                ],
            },
        ]

        return {
            "status": "prepared",
            "action": "withdraw_settled",
            "summary": {
                "pool_key": pool_key,
                "pool_id": pool_id,
                "balance_manager_id": bm_id,
                "base_type": _short_coin(base_type),
                "quote_type": _short_coin(quote_type),
            },
            "ptb_instructions": {
                "_schema": "1.0",
                "_note": (
                    f"Withdraw all settled tokens from BM on pool '{pool_key}'. "
                    "Step 0: withdraw_settled_amounts_permissionless (vault→BM). "
                    "Step 1: withdraw_all<Base> (BM→Coin). "
                    "Step 2: withdraw_all<Quote> (BM→Coin). "
                    "Step 3: transferObjects both to sender."
                ),
                "instructions": instructions,
            },
        }


def _parse_order_obj(
    obj: Any, order_id: str, base_scalar: int, quote_scalar: int
) -> dict[str, Any] | None:
    """Parse a DeepBook Order object from sui_getObject / sui_multiGetObjects."""
    if not isinstance(obj, dict):
        return None
    data = obj.get("data", {}) if isinstance(obj, dict) else {}
    content = data.get("content", {}) if isinstance(data, dict) else {}
    fields = content.get("fields", {}) if isinstance(content, dict) else {}
    if not fields:
        return None

    raw_price = int(fields.get("price", 0))
    raw_qty = int(fields.get("quantity", 0))
    raw_filled = int(fields.get("filled_quantity", 0)) or int(fields.get("filled", 0))
    remaining = raw_qty - raw_filled
    is_bid = bool(fields.get("is_bid", False))
    expires_at = int(fields.get("expire_timestamp", 0)) or int(fields.get("expiration", 0))

    # Determine status
    if remaining <= 0:
        status = "filled"
    elif expires_at and expires_at < int(time.time() * 1000):
        status = "expired"
    else:
        status = "open"

    # Which scalar to use for price display depends on the pool
    scalar = base_scalar
    price_scalar = quote_scalar

    return {
        "order_id": order_id,
        "side": "bid" if is_bid else "ask",
        "price_raw": raw_price,
        "quantity_raw": raw_qty,
        "filled_raw": raw_filled,
        "remaining_raw": remaining,
        "status": status,
        "price": f"{_fmt_amount(raw_price, price_scalar)}" if raw_price else "0",
        "quantity": f"{_fmt_amount(raw_qty, scalar)}",
        "filled": f"{_fmt_amount(raw_filled, scalar)}",
        "remaining": f"{_fmt_amount(remaining, scalar)}",
        "expires_at_ms": expires_at,
        "is_bid": is_bid,
    }


def _safe_uuid(raw: Any) -> "UUID | None":
    from uuid import UUID
    if raw is None:
        return None
    if isinstance(raw, UUID):
        return raw
    try:
        return UUID(str(raw))
    except (ValueError, TypeError):
        return None


def _fmt_amount(raw: int, scalar: int) -> str:
    """Format a raw amount with the given scalar for human readability."""
    whole = raw // scalar
    frac = raw % scalar
    return f"{whole}.{frac:09d}".rstrip("0").rstrip(".")


# ════════════════════════════════════════════════════════════════════
# FindTradingContextTool — query local DB for BM + order IDs
# ════════════════════════════════════════════════════════════════════


class FindTradingContextTool(BaseTool):
    name = "find_trading_context"
    aliases = ["my_orders", "get_my_orders", "trading_context", "find_balance_manager"]
    description = (
        "Find the BalanceManager ID and open order IDs for the current user "
        "by querying the local database. Use this BEFORE cancel_order or "
        "get_open_orders so you don't need to guess the BM ID or search "
        "on-chain. Returns saved order records with their BM IDs, order IDs, "
        "pool keys, and status. "
        "Pass delegation_id to filter by a specific delegation, or omit to "
        "get all trading context for the current user. "
        "Then use cancel_order with the returned balance_manager_id + order_ids."
    )
    category = ToolCategory.SUI
    is_read_only = True
    timeout_sec = 15

    search_hint = "find balance manager order IDs my orders trading context saved orders"

    @property
    def parameters(self) -> dict[str, Any]:
        return {
            "type": "object",
            "properties": {
                "delegation_id": {
                    "type": "string",
                    "description": "Optional delegation object ID to filter by.",
                },
                "status": {
                    "type": "string",
                    "enum": ["open", "filled", "cancelled"],
                    "description": "Filter by order status. Default: open.",
                },
            },
            "required": [],
        }

    async def execute(self, params: dict[str, Any], context: ToolContext) -> Any:
        from sqlmodel import select
        from suiagent.services.database.models.order_record import OrderRecord
        from suiagent.services.database.models.delegation import DelegationRecord

        db = context.db
        if db is None:
            return {"error": "Database not available"}

        delegation_id = params.get("delegation_id")
        status = params.get("status", "open")

        # Query order records for this user
        stmt = select(OrderRecord).order_by(OrderRecord.created_at.desc())
        if delegation_id:
            stmt = stmt.where(OrderRecord.delegation_id == delegation_id)
        uid = _safe_uuid(context.user_id)
        if uid:
            stmt = stmt.where(OrderRecord.user_id == uid)
        if status:
            stmt = stmt.where(OrderRecord.status == status)

        result = await db.execute(stmt)
        records = list(result.scalars().all())

        if not records:
            # Fallback: query delegations and try to find associated BMs
            d_stmt = select(DelegationRecord).order_by(DelegationRecord.created_at.desc()).limit(5)
            if uid:
                d_stmt = d_stmt.where(DelegationRecord.user_id == uid)
            d_result = await db.execute(d_stmt)
            delegations = list(d_result.scalars().all())
            return {
                "orders": [],
                "count": 0,
                "_note": (
                    "No saved order records found. Saved order records are created "
                    "when place_grid_orders executes on-chain. The agent may need "
                    "to search on-chain via the Sui explorer or transaction effects. "
                    f"Found {len(delegations)} recent delegations for this user."
                ),
                "delegations": [
                    {"id": str(d.id), "object_id": d.delegation_object_id, "token_type": d.token_type}
                    for d in delegations
                ],
            }

        # Group by BM + pool
        bm_map: dict[str, dict[str, Any]] = {}
        for rec in records:
            key = f"{rec.balance_manager_id}|{rec.pool_key}"
            if key not in bm_map:
                bm_map[key] = {
                    "balance_manager_id": rec.balance_manager_id,
                    "pool_key": rec.pool_key,
                    "pool_id": rec.pool_id,
                    "delegation_id": rec.delegation_id,
                    "network": rec.network,
                    "order_ids": [],
                    "orders": [],
                }
            bm_map[key]["order_ids"].append(rec.order_id)
            bm_map[key]["orders"].append({
                "order_id": rec.order_id,
                "side": rec.side,
                "price_raw": rec.price_raw,
                "quantity_raw": rec.quantity_raw,
                "status": rec.status,
                "filled_raw": rec.filled_raw,
                "tx_digest": rec.tx_digest,
            })

        return {
            "balance_managers": list(bm_map.values()),
            "total_bms": len(bm_map),
            "total_orders": len(records),
            "_note": (
                "Use balance_manager_id from the first entry for get_open_orders. "
                "Use balance_manager_id + order_ids for cancel_order. "
                "All parameters here come from the local DB — no need to search on-chain."
            ),
        }
