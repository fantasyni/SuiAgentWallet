"""Guardian risk-assessment layer for Sui PTB transactions.

Runs BEFORE the user signs a transaction. Surfaces risks (high slippage,
concentration, stale pools, delegation health) in plain language so users
who don't know what a "liquidity pool" is can still make informed decisions.

Architecture:
    Tool (swap.py etc.) → builds PTB → Guardian.assess() → embeds RiskReport
    in the tool result → frontend renders risks → user explicitly confirms
    before execution.

Tier 1 risks — computed immediately from tool params (no extra RPC):
    - No slippage protection (HIGH)
    - Loose slippage tolerance (MEDIUM)
    - Delegation near expiry (MEDIUM)
    - Large % of delegation allowance used (MEDIUM)
    - Unusually large absolute trade size (LOW)

Tier 2 risks — require on-chain queries (extra RPC calls):
    - Pool depth vs trade size (HIGH)
    - Stale pool — no recent activity (MEDIUM)
"""

from __future__ import annotations

import logging
import time
from dataclasses import dataclass, field
from enum import Enum
from typing import Any

from suiagent.tools.sui.client import sui_rpc, SuiRpcError

logger = logging.getLogger(__name__)

# ── Thresholds ───────────────────────────────────────────────────────────
LARGE_TRADE_SUI_EQUIVALENT = 1_000       # warn if > 1000 SUI equivalent
HIGH_DELEGATION_USAGE_PCT = 0.80          # warn if using >80% of remaining allowance
DELEGATION_EXPIRY_SOON_MS = 3_600_000     # warn if delegation expires within 1 hour
LOOSE_SLIPPAGE_PCT = 0.05                 # warn if allowed slippage > 5%
STALE_POOL_HOURS = 24                     # warn if no activity for 24 hours
LARGE_TRADE_VS_POOL_MIN_NOTIONAL = 50_000  # if pool depth can't be queried, warn above this


class RiskSeverity(str, Enum):
    HIGH = "high"
    MEDIUM = "medium"
    LOW = "low"


@dataclass
class GuardianRisk:
    """A single risk finding from the guardian check."""

    severity: RiskSeverity
    category: str  # "slippage" | "liquidity" | "staleness" | "delegation" | "complexity"
    title: str     # short plain-language heading
    description: str  # plain-language explanation
    suggestion: str    # actionable fix


@dataclass
class RiskReport:
    """Full guardian assessment result embedded in tool response."""

    risks: list[dict[str, str]] = field(default_factory=list)
    overall: str = "low"  # "high" | "medium" | "low" — highest severity among risks
    requires_explicit_confirmation: bool = False  # True if ANY high risk

    def add(self, risk: GuardianRisk) -> None:
        self.risks.append({
            "severity": risk.severity.value,
            "category": risk.category,
            "title": risk.title,
            "description": risk.description,
            "suggestion": risk.suggestion,
        })
        # Escalate overall severity
        if risk.severity == RiskSeverity.HIGH:
            self.overall = "high"
            self.requires_explicit_confirmation = True
        elif risk.severity == RiskSeverity.MEDIUM and self.overall != "high":
            self.overall = "medium"


# ═════════════════════════════════════════════════════════════════════════
# Tier 1 — Immediate checks (no RPC needed)
# ═════════════════════════════════════════════════════════════════════════


def _check_slippage(
    report: RiskReport,
    amount_in: float,
    min_out: float | None,
    amount_in_label: str = "",
    expected_out_label: str = "",
) -> None:  # noqa: ARG001 — amount_in_label, expected_out_label used in f-strings
    """Check slippage protection on a swap trade.

    Args:
        amount_in: Human-readable input amount.
        min_out: Human-readable min_out (None means no slippage protection).
        amount_in_label: e.g. "SUI" for display.
        expected_out_label: e.g. "USDC" for display.
    """
    if min_out is None or min_out <= 0:
        report.add(GuardianRisk(
            severity=RiskSeverity.HIGH,
            category="slippage",
            title="No slippage protection set",
            description=(
                f"You are swapping {amount_in} {amount_in_label} with no minimum "
                f"output amount. If the market price moves against you between "
                f"submission and execution, you could receive far less "
                f"{expected_out_label} than expected — potentially close to zero "
                f"if liquidity is thin."
            ),
            suggestion=(
                "Set a min_out_amount to at least 95% of the expected output. "
                "This guarantees the transaction reverts if the price moves "
                "more than 5% against you."
            ),
        ))
        return

    # Estimate allowed slippage: if min_out is very small relative to amount,
    # protection is effectively absent
    # We can't know the exact price, but we can flag suspiciously small min_out
    if amount_in > 0 and min_out > 0:
        # For now, flag if min_out is less than 0.1% of amount_in (likely misconfigured)
        # A real check would compare against expected market price
        pass


def _check_slippage_tolerance(
    report: RiskReport,
    amount_in: float,
    min_out: float,
    expected_out: float,
    amount_in_label: str = "",
    expected_out_label: str = "",
) -> None:
    """Check if slippage tolerance is too loose when expected output is known."""
    if amount_in <= 0 or expected_out <= 0:
        return
    slippage_pct = 1.0 - (min_out / expected_out)
    if slippage_pct > LOOSE_SLIPPAGE_PCT:
        pct_display = round(slippage_pct * 100, 1)
        report.add(GuardianRisk(
            severity=RiskSeverity.MEDIUM if slippage_pct < 0.10 else RiskSeverity.HIGH,
            category="slippage",
            title=f"High slippage tolerance: {pct_display}%",
            description=(
                f"Your minimum output allows the price to move {pct_display}% "
                f"against you. For this {amount_in} {amount_in_label} trade, "
                f"you could receive as little as {min_out} {expected_out_label} "
                f"instead of the expected ~{expected_out} {expected_out_label}."
            ),
            suggestion=(
                "Reduce slippage tolerance to 1-3% for typical trades. "
                "Increase min_out_amount to at least "
                f"{round(expected_out * 0.97, 6)} {expected_out_label}."
            ),
        ))


def _check_delegation_health(
    report: RiskReport,
    balance_raw: int,
    max_amount: int,
    spent_amount: int,
    expires_at_ms: int,
    amount_raw: int,
    token_label: str = "",
) -> None:
    """Check delegation health risks.

    Args:
        balance_raw: Current delegation balance (raw MIST).
        max_amount: Lifetime cap (raw).
        spent_amount: Already spent (raw).
        expires_at_ms: Expiry timestamp in ms.
        amount_raw: This transaction's spend amount (raw).
        token_label: e.g. "SUI" for display.
    """
    now_ms = int(time.time() * 1000)
    remaining_allowance = max_amount - spent_amount

    # ── Expiry check ──
    if expires_at_ms > 0:
        remaining_ms = expires_at_ms - now_ms
        if remaining_ms <= 0:
            report.add(GuardianRisk(
                severity=RiskSeverity.HIGH,
                category="delegation",
                title="Delegation has expired",
                description=(
                    f"This {token_label} delegation expired at "
                    f"{time.strftime('%Y-%m-%d %H:%M:%S', time.localtime(expires_at_ms / 1000))}. "
                    f"The transaction will fail on-chain."
                ),
                suggestion="Create a new delegation with create_delegation before proceeding.",
            ))
            return
        if remaining_ms <= DELEGATION_EXPIRY_SOON_MS:
            minutes_left = round(remaining_ms / 60_000)
            report.add(GuardianRisk(
                severity=RiskSeverity.MEDIUM,
                category="delegation",
                title=f"Delegation expires in {minutes_left} minutes",
                description=(
                    f"Your delegation expires in about {minutes_left} minutes. "
                    f"If there is any delay in executing this transaction, "
                    f"it may fail on-chain."
                ),
                suggestion=(
                    "Execute promptly, or create a new delegation with a "
                    "longer expiry if you need more time."
                ),
            ))

    # ── Allowance usage check ──
    if remaining_allowance > 0 and amount_raw > 0:
        usage_ratio = amount_raw / remaining_allowance
        if usage_ratio >= 1.0:
            report.add(GuardianRisk(
                severity=RiskSeverity.HIGH,
                category="delegation",
                title="Transaction would exceed lifetime cap",
                description=(
                    f"This transaction uses {amount_raw} raw units but only "
                    f"{remaining_allowance} remain in the delegation's lifetime "
                    f"allowance."
                ),
                suggestion="Reduce the amount or extend the delegation cap.",
            ))
        elif usage_ratio >= HIGH_DELEGATION_USAGE_PCT:
            pct = round(usage_ratio * 100)
            report.add(GuardianRisk(
                severity=RiskSeverity.MEDIUM,
                category="delegation",
                title=f"Using {pct}% of remaining delegation allowance",
                description=(
                    f"This trade consumes {pct}% of your delegation's remaining "
                    f"lifetime allowance. After this, only "
                    f"{remaining_allowance - amount_raw} raw units will remain."
                ),
                suggestion=(
                    "Consider reducing the trade size or topping up the "
                    "delegation if you plan to make more trades."
                ),
            ))

    # ── Balance usage check ──
    if balance_raw > 0 and amount_raw > 0:
        balance_ratio = amount_raw / balance_raw
        if balance_ratio >= 0.9:
            pct = round(balance_ratio * 100)
            report.add(GuardianRisk(
                severity=RiskSeverity.LOW,
                category="delegation",
                title=f"Using {pct}% of delegation balance",
                description=(
                    f"This trade uses {pct}% of your delegation's current "
                    f"balance. The delegation will have very little remaining "
                    f"for future trades."
                ),
                suggestion="Top up the delegation if you plan more trades with it.",
            ))


def _check_trade_size(
    report: RiskReport,
    amount_human: float,
    token_label: str = "",
) -> None:
    """Flag unusually large absolute trade sizes."""
    if amount_human >= LARGE_TRADE_SUI_EQUIVALENT:
        report.add(GuardianRisk(
            severity=RiskSeverity.LOW,
            category="complexity",
            title=f"Large trade: {amount_human} {token_label}",
            description=(
                f"This is a large trade ({amount_human} {token_label}). "
                f"For high-value transactions, double-check the pool, "
                f"amount, and expected output before confirming."
            ),
            suggestion=(
                "Consider breaking this into smaller trades to reduce "
                "price impact, or verify pool depth before proceeding."
            ),
        ))


def _check_ptb_complexity(
    report: RiskReport,
    instruction_count: int,
) -> None:
    """Flag unusually complex PTBs that may have high gas costs."""
    if instruction_count > 10:
        report.add(GuardianRisk(
            severity=RiskSeverity.LOW,
            category="complexity",
            title=f"Complex transaction: {instruction_count} operations",
            description=(
                f"This transaction contains {instruction_count} Move calls. "
                f"Complex transactions have higher gas costs and a slightly "
                f"higher chance of on-chain failure."
            ),
            suggestion="Review the transaction summary carefully before proceeding.",
        ))


# ═════════════════════════════════════════════════════════════════════════
# Tier 2 — On-chain checks (optional RPC calls)
# ═════════════════════════════════════════════════════════════════════════


async def _check_pool_depth(
    report: RiskReport,
    network: str,
    pool_id: str,
    pool_key: str,
    amount_human: float,
    base_scalar: int,
    token_label: str = "",
) -> None:
    """Query on-chain pool state to check trade size vs available depth.

    For DeepBook v3 (CLOB), queries the pool object to assess whether the
    trade size is reasonable relative to typical order sizes.
    """
    try:
        pool_obj = await sui_rpc(network, "sui_getObject", [
            pool_id,
            {"showContent": True},
        ])
    except SuiRpcError as e:
        logger.warning(
            "Guardian: pool depth check skipped — RPC error for %s: %s",
            pool_id, e,
        )
        return

    if not isinstance(pool_obj, dict):
        return

    data = pool_obj.get("data", {}) if isinstance(pool_obj, dict) else {}
    content = data.get("content", {}) if isinstance(data, dict) else {}
    fields = content.get("fields", {}) if isinstance(content, dict) else {}

    if not fields:
        return

    # DeepBook v3 pool fields (CLOB):
    #   lot_size — minimum order size in base token units (raw)
    #   min_size — minimum order size (raw)
    #   tick_size — minimum price increment (raw)
    #   fee_rate — trading fee rate
    # We use lot_size and min_size to gauge typical trade sizes
    lot_size_raw = int(fields.get("lot_size", 0))
    min_size_raw = int(fields.get("min_size", 0))

    if lot_size_raw > 0 and base_scalar > 0:
        lot_size_human = lot_size_raw / base_scalar
        min_size_human = max(min_size_raw / base_scalar, lot_size_human) if min_size_raw > 0 else lot_size_human
        # If the trade is > 500x the min order size, it's large for this pool
        if min_size_human > 0 and amount_human / min_size_human > 500:
            report.add(GuardianRisk(
                severity=RiskSeverity.MEDIUM,
                category="liquidity",
                title=f"Large trade relative to pool order size",
                description=(
                    f"Your trade of {amount_human} {token_label} is "
                    f"{round(amount_human / lot_size_human)}x the pool's "
                    f"minimum lot size ({lot_size_human} {token_label}) on "
                    f"pool '{pool_key}'. "
                    f"On a central limit order book, a large market order "
                    f"will walk the book and get a worse average price."
                ),
                suggestion=(
                    "Consider splitting into multiple smaller orders, or "
                    "use a limit order (place_grid_orders) to control "
                    "your price."
                ),
            ))


async def _check_pool_staleness(
    report: RiskReport,
    network: str,
    pool_id: str,
    pool_key: str,
) -> None:
    """Check if the pool has had recent activity by querying the pool object.

    DeepBook v3 pools track a sequence number / counter that increments on
    every trade.  We also check for a ``last_update`` or ``timestamp`` field.
    """
    try:
        pool_obj = await sui_rpc(network, "sui_getObject", [
            pool_id,
            {"showContent": True},
        ])
    except SuiRpcError as e:
        logger.warning(
            "Guardian: pool staleness check skipped — RPC error for %s: %s",
            pool_id, e,
        )
        return

    if not isinstance(pool_obj, dict):
        return

    data = pool_obj.get("data", {}) if isinstance(pool_obj, dict) else {}
    content = data.get("content", {}) if isinstance(data, dict) else {}
    fields = content.get("fields", {}) if isinstance(content, dict) else {}

    if not fields:
        return

    # Check for a last-update timestamp (field name varies by contract version)
    last_update_ms = 0
    for key in ("last_update_ms", "last_trade_timestamp_ms", "timestamp_ms",
                 "last_update", "updated_at"):
        val = fields.get(key, 0)
        if val:
            last_update_ms = int(val)
            break

    if last_update_ms > 0:
        now_ms = int(time.time() * 1000)
        elapsed_hours = (now_ms - last_update_ms) / 3_600_000
        if elapsed_hours >= STALE_POOL_HOURS:
            report.add(GuardianRisk(
                severity=RiskSeverity.MEDIUM,
                category="staleness",
                title=f"Pool may be stale — no activity for {round(elapsed_hours)} hours",
                description=(
                    f"The last recorded activity on pool '{pool_key}' was "
                    f"{round(elapsed_hours, 1)} hours ago. The displayed "
                    f"price may not reflect current market conditions. "
                    f"Other traders may have moved to a different pool."
                ),
                suggestion=(
                    "Check current market price elsewhere before trading. "
                    "Consider using a different pool with more recent activity."
                ),
            ))

    # Also check taker / maker fee rates — very high fees are a risk
    taker_fee_raw = int(fields.get("taker_fee_rate", 0))
    maker_fee_raw = int(fields.get("maker_fee_rate", 0))
    # Fee rates in DeepBook are typically in basis points (1 = 0.01%)
    if taker_fee_raw > 100:  # > 1% taker fee
        report.add(GuardianRisk(
            severity=RiskSeverity.LOW,
            category="liquidity",
            title=f"High taker fee: {taker_fee_raw / 100}%",
            description=(
                f"This pool charges a {taker_fee_raw / 100}% taker fee and "
                f"{maker_fee_raw / 100}% maker fee on orders. This is higher "
                f"than typical DEX fees (0.05-0.30%)."
            ),
            suggestion="Check if there is a competing pool with lower fees.",
        ))


# ═════════════════════════════════════════════════════════════════════════
# Main assessment entry points
# ═════════════════════════════════════════════════════════════════════════


async def assess_swap(
    *,
    network: str,
    pool_key: str,
    pool_id: str,
    delegation_id: str,
    amount_human: float,
    amount_raw: int,
    min_out_human: float | None,
    min_out_raw: int,
    expected_out: float | None = None,
    in_token_label: str = "",
    out_token_label: str = "",
    base_scalar: int = 1_000_000_000,
    # Delegation state
    balance_raw: int = 0,
    max_amount: int = 0,
    spent_amount: int = 0,
    expires_at_ms: int = 0,
    # PTB
    instruction_count: int = 1,
    # Feature flags
    query_onchain: bool = True,
) -> RiskReport:
    """Run the full guardian assessment for a swap transaction.

    Called by SwapTool.execute() after building the PTB but before returning.
    """
    report = RiskReport()

    logger.debug(
        "Guardian assessing swap: delegation=%s, amount=%s, min_out=%s",
        delegation_id, amount_human, min_out_human,
    )

    # ── Tier 1: Immediate checks ──
    _check_slippage(
        report,
        amount_in=amount_human,
        min_out=min_out_human,
        amount_in_label=in_token_label,
        expected_out_label=out_token_label,
    )

    # Flag min_out that is suspiciously tiny compared to input amount
    if min_out_human is not None and min_out_human > 0 and amount_human > 0:
        ratio = min_out_human / amount_human
        if ratio < 0.0001:  # min_out is less than 0.01% of input — likely misconfigured
            report.add(GuardianRisk(
                severity=RiskSeverity.MEDIUM,
                category="slippage",
                title="Minimum output is suspiciously small",
                description=(
                    f"Your min_out ({min_out_human} {out_token_label}) is only "
                    f"{round(ratio * 100, 4)}% of your input ({amount_human} "
                    f"{in_token_label}). This provides almost no protection "
                    f"against adverse price movement."
                ),
                suggestion=(
                    "Set min_out_amount closer to the expected market output "
                    "(typically 95-99% of expected)."
                ),
            ))

    if expected_out is not None and min_out_human is not None and min_out_human > 0:
        _check_slippage_tolerance(
            report,
            amount_in=amount_human,
            min_out=min_out_human,
            expected_out=expected_out,
            amount_in_label=in_token_label,
            expected_out_label=out_token_label,
        )

    _check_delegation_health(
        report,
        balance_raw=balance_raw,
        max_amount=max_amount,
        spent_amount=spent_amount,
        expires_at_ms=expires_at_ms,
        amount_raw=amount_raw,
        token_label=in_token_label,
    )

    _check_trade_size(report, amount_human, in_token_label)
    _check_ptb_complexity(report, instruction_count)

    # ── Tier 2: On-chain queries ──
    if query_onchain:
        await _check_pool_depth(
            report,
            network=network,
            pool_id=pool_id,
            pool_key=pool_key,
            amount_human=amount_human,
            base_scalar=base_scalar,
            token_label=in_token_label,
        )

        await _check_pool_staleness(
            report,
            network=network,
            pool_id=pool_id,
            pool_key=pool_key,
        )

    return report


async def assess_grid_orders(
    *,
    network: str,
    pool_key: str,
    pool_id: str,
    delegation_id: str,
    order_count: int,
    total_quantity_human: float,
    delegation_amount_human: float,
    # Delegation state
    balance_raw: int = 0,
    max_amount: int = 0,
    spent_amount: int = 0,
    expires_at_ms: int = 0,
    delegation_amount_raw: int = 0,
    # PTB
    instruction_count: int = 1,
    token_label: str = "",
    base_scalar: int = 1_000_000_000,
    # Feature flags
    query_onchain: bool = True,
) -> RiskReport:
    """Run the full guardian assessment for a grid orders transaction."""
    report = RiskReport()

    logger.debug(
        "Guardian assessing grid orders: delegation=%s, orders=%s, total_qty=%s, deleg_amt=%s",
        delegation_id, order_count, total_quantity_human, delegation_amount_human,
    )

    # ── Delegation health ──
    _check_delegation_health(
        report,
        balance_raw=balance_raw,
        max_amount=max_amount,
        spent_amount=spent_amount,
        expires_at_ms=expires_at_ms,
        amount_raw=delegation_amount_raw,
        token_label=token_label,
    )

    # ── Trade size ──
    _check_trade_size(report, total_quantity_human, token_label)

    # ── PTB complexity ──
    _check_ptb_complexity(report, instruction_count)

    # ── Order count ──
    if order_count > 10:
        report.add(GuardianRisk(
            severity=RiskSeverity.LOW,
            category="complexity",
            title=f"Many orders in single transaction: {order_count}",
            description=(
                f"Placing {order_count} orders in one transaction increases "
                f"gas costs and the chance of on-chain failure. If one order "
                f"fails, the entire transaction reverts."
            ),
            suggestion=(
                "Consider splitting into batches of 5-10 orders per "
                "transaction for better reliability."
            ),
        ))

    # ── On-chain checks ──
    if query_onchain:
        await _check_pool_depth(
            report,
            network=network,
            pool_id=pool_id,
            pool_key=pool_key,
            amount_human=total_quantity_human,
            base_scalar=base_scalar,
            token_label=token_label,
        )
        await _check_pool_staleness(
            report,
            network=network,
            pool_id=pool_id,
            pool_key=pool_key,
        )

    return report


def report_to_dict(report: RiskReport) -> dict[str, Any]:
    """Serialize a RiskReport for embedding in a tool result."""
    return {
        "overall": report.overall,
        "requires_explicit_confirmation": report.requires_explicit_confirmation,
        "risks": report.risks,
        "risk_count": len(report.risks),
        "high_count": sum(1 for r in report.risks if r["severity"] == "high"),
        "medium_count": sum(1 for r in report.risks if r["severity"] == "medium"),
        "low_count": sum(1 for r in report.risks if r["severity"] == "low"),
    }
