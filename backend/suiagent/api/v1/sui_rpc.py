"""Sui RPC proxy — forwards JSON-RPC calls to the configured network's fullnode."""

from __future__ import annotations

import logging

import httpx
from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse

from suiagent.config.settings import get_settings

logger = logging.getLogger(__name__)

router = APIRouter()


def _get_upstream_rpc() -> dict[str, str]:
    settings = get_settings()
    return {
        "mainnet": settings.zklogin.sui_rpc_mainnet,
        "testnet": settings.zklogin.sui_rpc_testnet,
        "devnet": settings.zklogin.sui_rpc_devnet,
    }


@router.post("/rpc")
async def sui_rpc_proxy(request: Request):
    network = request.headers.get("x-sui-network", "devnet")
    upstream = _get_upstream_rpc().get(network, _get_upstream_rpc()["devnet"])

    body = await request.json()

    async with httpx.AsyncClient(timeout=60.0) as client:
        resp = await client.post(upstream, json=body)
        return JSONResponse(
            status_code=resp.status_code,
            content=resp.json(),
        )
