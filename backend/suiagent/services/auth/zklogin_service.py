"""zkLogin authentication service — JWT verification + salt derivation + prover integration."""

from __future__ import annotations

import hashlib
import hmac
import logging
from datetime import datetime, timedelta, timezone
from uuid import uuid4

import httpx
from jose import jwt as jose_jwt
from jose.exceptions import JWTError

from suiagent.config.settings import get_settings

logger = logging.getLogger(__name__)

settings = get_settings()


def derive_salt(iss: str, aud: str, sub: str, master_seed: str) -> str:
    """Deterministic salt via HKDF-SHA256.

    salt = HMAC-SHA256(prk, sub || 0x01)
    where prk = HMAC-SHA256(iss || aud, master_seed)
    """
    key_material = f"{iss}|{aud}".encode()
    info = sub.encode()
    seed_bytes = bytes.fromhex(master_seed)

    prk = hmac.new(key_material, seed_bytes, hashlib.sha256).digest()
    salt_bytes = hmac.new(prk, info + b"\x01", hashlib.sha256).digest()[:16]
    return str(int.from_bytes(salt_bytes, "big"))


async def verify_google_jwt(token: str) -> dict:
    """Verify Google-issued JWT via Google JWK endpoint."""
    async with httpx.AsyncClient(timeout=15.0) as client:
        resp = await client.get(
            "https://www.googleapis.com/oauth2/v3/certs"
        )
        resp.raise_for_status()
        jwks_data = resp.json()

    try:
        claims = jose_jwt.decode(
            token,
            jwks_data,
            algorithms=["RS256"],
            audience=settings.zklogin.google_client_id,
            options={"verify_exp": True, "verify_iat": True},
        )
        return claims
    except JWTError as e:
        raise ValueError(f"JWT verification failed: {e}")


async def request_zk_proof(
    jwt: str,
    extended_ephemeral_public_key: str,
    max_epoch: int,
    jwt_randomness: str,
    salt: str,
    key_claim_name: str = "sub",
    prover_url: str | None = None,
) -> dict:
    """Call Mysten zkLogin prover to generate ZK proof.

    If *prover_url* is omitted, falls back to the configured default
    (``settings.zklogin.prover_url``).
    """
    target_url = prover_url or settings.zklogin.prover_url
    logger.info("request_zk_proof → target_url=%s", target_url)
    async with httpx.AsyncClient(timeout=145.0, trust_env=False) as client:
        try:
            resp = await client.post(
                target_url,
                json={
                    "jwt": jwt,
                    "extendedEphemeralPublicKey": extended_ephemeral_public_key,
                    "maxEpoch": str(max_epoch),
                    "jwtRandomness": jwt_randomness,
                    "salt": salt,
                    "keyClaimName": key_claim_name,
                },
            )
        except httpx.ConnectError as e:
            logger.error("httpx.ConnectError: %s", e)
            raise ValueError(f"Cannot connect to prover: {e}")
        except Exception as e:
            logger.error("httpx unexpected error: %s (%s)", e, type(e).__name__)
            raise ValueError(f"Prover request failed: {e}")
        logger.info("prover responded: status=%d", resp.status_code)
        if resp.status_code != 200:
            body = resp.text
            logger.error("Prover returned %d: %s", resp.status_code, body[:500])
            raise ValueError(f"Prover error: HTTP {resp.status_code}")
        return resp.json()


def create_session_token(user_id: str, email: str, salt: str = "") -> str:
    """Issue a short-lived session JWT."""
    secret = settings.zklogin.session_token_secret
    if not secret:
        raise RuntimeError("SUIAGENT_ZKLOGIN_SESSION_TOKEN_SECRET not set")
    ttl = settings.zklogin.session_token_ttl_minutes
    now = datetime.now(timezone.utc)
    payload = {
        "sub": user_id,
        "email": email,
        "salt": salt,
        "iat": now,
        "exp": now + timedelta(minutes=ttl),
        "jti": uuid4().hex,
    }
    return jose_jwt.encode(payload, secret, algorithm="HS256")


def verify_session_token(token: str) -> dict | None:
    """Verify session token, return claims or None."""
    secret = settings.zklogin.session_token_secret
    if not secret:
        return None
    try:
        claims = jose_jwt.decode(token, secret, algorithms=["HS256"])
        return claims
    except JWTError:
        return None
