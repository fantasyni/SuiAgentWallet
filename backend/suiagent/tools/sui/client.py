"""Thin Sui RPC client shared by all Sui tools.

Uses the configured fullnode URL for each network (mainnet/testnet/devnet).
Read operations (queries) go directly to the fullnode; write operations
(building and submitting transactions) are handled by the tools themselves.
"""

from __future__ import annotations

import logging
from typing import Any

import httpx

logger = logging.getLogger(__name__)

RPC_URLS: dict[str, str] = {
    "mainnet": "https://fullnode.mainnet.sui.io",
    "testnet": "https://fullnode.testnet.sui.io",
    "devnet": "https://fullnode.devnet.sui.io",
}

# ──────────────────────────────────────────────────────────────────────
# Network-aware package / pool registry
# ──────────────────────────────────────────────────────────────────────

import os

# Delegation package (suiagent deployment)
DELEGATION_PACKAGE_ID = os.getenv(
    "SUIAGENT_SUI__DELEGATION_PACKAGE_ID",
    "0xd89e57d5e91e22e9db3fd5b04c7629ba79549a8a4b14ee04bce9465c0157b661",
)

# DeepBook v3 package IDs per network
DEEPBOOK_PACKAGE_IDS: dict[str, str] = {
    "testnet": "0x22be4cade64bf2d02412c7e8d0e8beea2f78828b948118d46735315409371a3c",
    "mainnet": "0x2c8d603bc51326b8c13cef9dd07031f408a48dddb541963357661df5d3204809",
}

DEEPBOOK_POOL_REGISTRIES: dict[str, str] = {
    "testnet": "0x7c256edbda983a2cd6f946655f4bf3f00a41043993781f8674a7046e8c0e11d1",
    "mainnet": "0xaf16199a2fb5b94a4165cfb8e7385d0af7ee9598920a47eeaf4e881a8ddf549d",
}

# Known coin types per network
KNOWN_COINS: dict[str, dict[str, str]] = {
    "testnet": {
        "SUI": "0x2::sui::SUI",
        "DBUSDC": "0xf7152c05930480cd740d7311b5b8b45c6f488e3a53a11c3f74a6fac36a52e0d7::DBUSDC::DBUSDC",
        "JUSTIN_COIN": "0x5a5ba4d6fdba67f8b3dcff13275cc8d8f0fb6690d705098e10faeec408ed2c89::justin_coin::JUSTIN_COIN",
    },
    "mainnet": {
        "SUI": "0x2::sui::SUI",
        "USDC": "0xdba34672e30cb065b1f93e3ab55318768fd6fef66c15942c9f7cb846e2f900e7::usdc::USDC",
        "DEEP": "0x36dbef866a1d62bf7328989a10fb2f07d769f4ee587c0de4a0a256e57e0a58a8::deep::DEEP",
    },
}

# Pool keys -> on-chain pool object IDs per network
KNOWN_POOLS: dict[str, dict[str, str]] = {
    "testnet": {
        "SUI_DBUSDC": "0x1c19362ca52b8ffd7a33cee805a67d40f31e6ba303753fd3a4cfdfacea7163a5",
        "DEEP_SUI": "0x48c95963e9eac37a316b7ae04a0deb761bcdcc2b67912374d6036e7f0e9bae9f",
    },
    "mainnet": {
        "SUI_USDC": "0xe05dafb5133bcffb8d59f4e12465dc0e9faeaa05e3e342a08fe135800e3e4407",
    },
}


def _for_network(network: str, mapping: dict[str, dict[str, str]]) -> dict[str, str]:
    """Pick the network-specific sub-mapping, falling back to testnet."""
    return mapping.get(network, mapping.get("testnet", {}))


def get_deepbook_package(network: str) -> str:
    return DEEPBOOK_PACKAGE_IDS.get(network, DEEPBOOK_PACKAGE_IDS["testnet"])


def get_deepbook_registry(network: str) -> str:
    return DEEPBOOK_POOL_REGISTRIES.get(network, DEEPBOOK_POOL_REGISTRIES["testnet"])


def get_known_pools(network: str) -> dict[str, str]:
    return _for_network(network, KNOWN_POOLS)


def get_known_coins(network: str) -> dict[str, str]:
    return _for_network(network, KNOWN_COINS)


# Legacy aliases for backward compatibility (default to testnet)
DEEPBOOK_PACKAGE_ID = get_deepbook_package("testnet")
DEEPBOOK_POOL_REGISTRY = get_deepbook_registry("testnet")


def get_rpc_url(network: str) -> str:
    return RPC_URLS.get(network, RPC_URLS["devnet"])


async def sui_rpc(network: str, method: str, params: list[Any]) -> Any:
    """Make a raw Sui JSON-RPC call and return the ``result`` field."""
    url = get_rpc_url(network)
    payload = {"jsonrpc": "2.0", "id": 1, "method": method, "params": params}
    async with httpx.AsyncClient(timeout=30.0) as http:
        resp = await http.post(url, json=payload)
        resp.raise_for_status()
        data = resp.json()
    if "error" in data:
        raise SuiRpcError(data["error"].get("message", str(data["error"])))
    return data.get("result")


async def sui_rpc_batch(network: str, calls: list[tuple[str, list[Any]]]) -> list[Any]:
    """Batch multiple RPC calls into a single HTTP request."""
    url = get_rpc_url(network)
    payload = [
        {"jsonrpc": "2.0", "id": i, "method": m, "params": p}
        for i, (m, p) in enumerate(calls)
    ]
    async with httpx.AsyncClient(timeout=30.0) as http:
        resp = await http.post(url, json=payload)
        resp.raise_for_status()
        results = resp.json()
    out: list[Any] = []
    for r in results:
        if isinstance(r, dict):
            if "error" in r:
                raise SuiRpcError(r["error"].get("message", str(r["error"])))
            out.append(r.get("result"))
        else:
            out.append(r)
    return out


def extract_type_arg(full_type: str) -> str | None:
    """Extract the inner type argument from a generic Move type string.

    e.g. '0x...::delegation::Delegation<0x2::sui::SUI>' → '0x2::sui::SUI'
    Returns None if the type is not generic.
    """
    if '<' in full_type and full_type.endswith('>'):
        return full_type[full_type.index('<') + 1:-1]
    return None


class SuiRpcError(Exception):
    """Wraps an error returned by the Sui fullnode."""
