"""Send tokens with zkLogin signing."""

from __future__ import annotations

import hashlib
import hmac
import logging
import os

import httpx
from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from suiagent.config.settings import get_settings

logger = logging.getLogger(__name__)

router = APIRouter()

def _get_rpc_urls() -> dict[str, str]:
    settings = get_settings()
    return {
        "mainnet": settings.zklogin.sui_rpc_mainnet,
        "testnet": settings.zklogin.sui_rpc_testnet,
        "devnet": settings.zklogin.sui_rpc_devnet,
    }
_default_prover = "https://prover-dev.mystenlabs.com/v1"
PROVER_URLS = {
    "mainnet": os.getenv("SUIAGENT_ZKLOGIN__PROVER_URL_MAINNET", _default_prover),
    "testnet": os.getenv("SUIAGENT_ZKLOGIN__PROVER_URL_TESTNET", _default_prover),
    "devnet": os.getenv("SUIAGENT_ZKLOGIN__PROVER_URL_DEVNET", _default_prover),
}


class ProverRequest(BaseModel):
    network: str = "devnet"
    jwt: str
    extendedEphemeralPublicKey: str
    jwtRandomness: str
    keyClaimName: str = "sub"
    maxEpoch: str
    transactionBytes: str  # base64 tx bytes from frontend


class SubmitRequest(BaseModel):
    network: str = "devnet"
    transactionBytes: str  # base64
    signature: str  # base64 zkLogin signature


@router.post("/prover")
async def call_prover(req: ProverRequest):
    """Call the zkLogin prover and return proof data + derived salt."""
    settings = get_settings()
    prover_url = PROVER_URLS.get(req.network, PROVER_URLS["devnet"])

    async with httpx.AsyncClient(timeout=60.0) as client:
        # Verify JWT and derive salt
        try:
            from jose import jwt as jose_jwt

            jwt_resp = await client.get(
                "https://www.googleapis.com/oauth2/v3/certs"
            )
            jwt_resp.raise_for_status()
            jwks_data = jwt_resp.json()
            claims = jose_jwt.decode(
                req.jwt,
                jwks_data,
                algorithms=["RS256"],
                options={"verify_exp": True},
            )
        except Exception as e:
            raise HTTPException(status_code=401, detail=f"JWT验证失败: {e}")

        seed = settings.zklogin.salt_master_seed
        key_material = f"{claims['iss']}|{claims['aud']}".encode()
        seed_bytes = bytes.fromhex(seed)
        prk = hmac.new(key_material, seed_bytes, hashlib.sha256).digest()
        salt_bytes = hmac.new(
            prk, claims["sub"].encode() + b"\x01", hashlib.sha256
        ).digest()[:16]
        salt = str(int.from_bytes(salt_bytes, "big"))

        # Call prover
        prover_body = {
            "jwt": req.jwt,
            "extendedEphemeralPublicKey": req.extendedEphemeralPublicKey,
            "maxEpoch": req.maxEpoch,
            "jwtRandomness": req.jwtRandomness,
            "salt": salt,
            "keyClaimName": req.keyClaimName,
            "transactionBytes": req.transactionBytes,
        }
        prover_resp = await client.post(prover_url, json=prover_body, timeout=60.0)

        if prover_resp.status_code != 200:
            body = prover_resp.text
            logger.error(
                "Prover returned %d: %s", prover_resp.status_code, body[:500]
            )
            raise HTTPException(
                status_code=502, detail=f"Prover错误: HTTP {prover_resp.status_code}"
            )

        proof_data = prover_resp.json()

        return {"proofData": proof_data, "salt": salt}


@router.post("/submit")
async def submit_tx(req: SubmitRequest):
    """Submit a signed transaction."""
    rpc_url = _get_rpc_urls().get(req.network, _get_rpc_urls()["devnet"])

    logger.error(rpc_url)
    async with httpx.AsyncClient(timeout=60.0) as client:
        try:
            submit_resp = await client.post(
                rpc_url,
                json={
                    "jsonrpc": "2.0",
                    "id": 1,
                    "method": "sui_executeTransactionBlock",
                    "params": [
                        req.transactionBytes,
                        [req.signature],
                    ],
                },
            )
        except httpx.ReadTimeout:
            raise HTTPException(status_code=504, detail="Sui RPC 超时，请重试")
        except httpx.ConnectError as e:
            raise HTTPException(status_code=502, detail=f"无法连接 Sui RPC: {e}")

        if submit_resp.status_code != 200:
            body = submit_resp.text[:500]
            raise HTTPException(
                status_code=502,
                detail=f"Sui RPC 返回 {submit_resp.status_code}: {body}",
            )

        try:
            submit_data = submit_resp.json()
        except Exception:
            body = submit_resp.text[:500] if submit_resp.text else "(empty body)"
            raise HTTPException(
                status_code=502, detail=f"Sui RPC 返回非JSON响应: {body}"
            )

        if "error" in submit_data:
            raise HTTPException(
                status_code=500,
                detail=f"交易执行失败: {submit_data['error'].get('message', submit_data['error'])}",
            )

        result = submit_data.get("result", {})
        digest = result.get("digest", "")
        effects = result.get("effects", {})
        created_ids = (
            [obj.get("objectId") for obj in effects.get("created", [])]
            if effects
            else []
        )
        return {
            "digest": digest,
            "status": "success",
            "effects": effects,
            "createdObjectIds": created_ids,
        }
