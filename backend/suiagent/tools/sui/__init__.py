"""Sui blockchain tools for agent delegation and Deepbook trading.

Tools:
    check_delegation  — Query on-chain delegation state (constraints, usage, status)
    create_delegation — Build PTB to create a new on-chain Delegation
    list_delegations  — List locally saved delegation records
    revoke_delegation — Build PTB to permanently revoke a delegation
    get_pool_info     — Fetch Deepbook pool price, depth, and configuration
    place_grid_orders — Batch-place limit buy/sell orders on Deepbook
    cancel_order      — Cancel a single open order
    get_open_orders   — List filled and unfilled orders for a BalanceManager
    get_trade_history — Retrieve on-chain TradeRecord objects for a delegation
    swap              — Swap tokens directly on Deepbook via delegation (no BM)
    withdraw_settled  — Withdraw settled tokens from BM to wallet
"""

from suiagent.tools.sui.check_delegation import CheckDelegationTool
from suiagent.tools.sui.create_delegation import CreateDelegationTool
from suiagent.tools.sui.list_delegations import ListDelegationsTool
from suiagent.tools.sui.revoke_delegation import RevokeDelegationTool
from suiagent.tools.sui.pool_info import GetPoolInfoTool
from suiagent.tools.sui.deepbook_trade import (
    CancelOrderTool,
    FindTradingContextTool,
    GetOpenOrdersTool,
    PlaceGridOrdersTool,
    WithdrawSettledTool,
)
from suiagent.tools.sui.trade_history import GetTradeHistoryTool
from suiagent.tools.sui.swap import SwapTool

__all__ = [
    "CheckDelegationTool",
    "CreateDelegationTool",
    "ListDelegationsTool",
    "RevokeDelegationTool",
    "GetPoolInfoTool",
    "PlaceGridOrdersTool",
    "CancelOrderTool",
    "FindTradingContextTool",
    "GetOpenOrdersTool",
    "GetTradeHistoryTool",
    "SwapTool",
    "WithdrawSettledTool",
]
