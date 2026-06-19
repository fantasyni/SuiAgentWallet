"""zkLogin authentication API endpoints."""

from __future__ import annotations

import logging

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel

from suiagent.config.settings import get_settings
from suiagent.services.auth.zklogin_service import (
    create_session_token,
    derive_salt,
    request_zk_proof,
    verify_google_jwt,
    verify_session_token,
)

logger = logging.getLogger(__name__)

router = APIRouter()


class AuthenticateRequest(BaseModel):
    jwt: str
    extendedEphemeralPublicKey: str
    maxEpoch: int
    jwtRandomness: str
    keyClaimName: str = "sub"
    network: str = "devnet"


class AuthenticateResponse(BaseModel):
    session_token: str
    salt: str
    email: str
    proof_data: dict


class MeResponse(BaseModel):
    sui_address: str
    email: str
    oauth_provider: str
    salt: str


@router.post("/authenticate", response_model=AuthenticateResponse)
async def authenticate(req: AuthenticateRequest):
    settings = get_settings()
    if not settings.zklogin.enabled:
        raise HTTPException(status_code=501, detail="zkLogin not enabled")
    if not settings.zklogin.salt_master_seed:
        raise HTTPException(
            status_code=500,
            detail="SUIAGENT_ZKLOGIN_SALT_MASTER_SEED not configured",
        )

    # 1. Verify Google JWT
    try:
        claims = await verify_google_jwt(req.jwt)
    except ValueError as e:
        raise HTTPException(status_code=401, detail=str(e))

    # 2. Derive deterministic salt
    salt = derive_salt(
        iss=claims["iss"],
        aud=claims["aud"],
        sub=claims["sub"],
        master_seed=settings.zklogin.salt_master_seed,
    )

    # 3. Request ZK proof from prover (network-aware)
    try:
        from suiagent.api.v1.sui_send import PROVER_URLS
        prover_url = PROVER_URLS.get(req.network, PROVER_URLS["devnet"])
        proof_data = await request_zk_proof(
            jwt=req.jwt,
            extended_ephemeral_public_key=req.extendedEphemeralPublicKey,
            max_epoch=req.maxEpoch,
            jwt_randomness=req.jwtRandomness,
            salt=salt,
            key_claim_name=req.keyClaimName,
            prover_url=prover_url,
        )
        logger.info(
            "ZK proof generated: sub=%s iss=%s",
            claims.get("sub"),
            claims.get("iss"),
        )
    except ValueError as e:
        logger.error("Prover request failed: %s", e)
        raise HTTPException(status_code=502, detail=f"Prover error: {e}")

    # 4. Issue session token (embed salt so /me can return it)
    user_id = claims["sub"]
    email = claims.get("email", "")
    token = create_session_token(user_id=user_id, email=email, salt=salt)

    return AuthenticateResponse(
        session_token=token,
        salt=salt,
        email=email,
        proof_data=proof_data,
    )


@router.get("/me", response_model=MeResponse)
async def get_me(request: Request):
    auth_header = request.headers.get("Authorization", "")
    if not auth_header.startswith("Bearer "):
        raise HTTPException(status_code=401, detail="Missing token")

    claims = verify_session_token(auth_header[7:])
    if not claims:
        raise HTTPException(status_code=401, detail="Invalid or expired token")

    return MeResponse(
        sui_address="",
        email=claims.get("email", ""),
        oauth_provider="google",
        salt=claims.get("salt", ""),
    )
