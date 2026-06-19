"""Central API router that aggregates all versioned sub-routers."""

from __future__ import annotations

import logging

from fastapi import APIRouter

logger = logging.getLogger(__name__)

api_router = APIRouter()

# ---------------------------------------------------------------------------
# v1 sub-routers
# ---------------------------------------------------------------------------

v1_router = APIRouter(prefix="/v1")

try:
    from suiagent.api.v1 import meta as v1_meta
    v1_router.include_router(v1_meta.router, prefix="/meta", tags=["v1-meta"])
except ImportError as e:
    logger.warning("Failed to import v1/meta: %s", e)

try:
    from suiagent.api.v1 import health as v1_health
    v1_router.include_router(v1_health.router, prefix="/health", tags=["v1-health"])
except ImportError as e:
    logger.warning("Failed to import v1/health: %s", e)

try:
    from suiagent.api.v1 import chat as v1_chat
    v1_router.include_router(v1_chat.router, prefix="/chat", tags=["v1-chat"])
except ImportError as e:
    logger.warning("Failed to import v1/chat: %s", e)

try:
    from suiagent.api.v1 import tools as v1_tools
    v1_router.include_router(v1_tools.router, prefix="/tools", tags=["v1-tools"])
except ImportError as e:
    logger.warning("Failed to import v1/tools: %s", e)

try:
    from suiagent.api.v1 import rules as v1_rules
    v1_router.include_router(v1_rules.router, prefix="/rules", tags=["v1-rules"])
except ImportError as e:
    logger.warning("Failed to import v1/rules: %s", e)

try:
    from suiagent.api.v1 import models as v1_models
    v1_router.include_router(v1_models.router, prefix="/models", tags=["v1-models"])
except ImportError as e:
    logger.warning("Failed to import v1/models: %s", e)

try:
    from suiagent.api.v1 import zklogin as v1_zklogin
    v1_router.include_router(v1_zklogin.router, prefix="/zklogin", tags=["v1-zklogin"])
except ImportError as e:
    logger.warning("Failed to import v1/zklogin: %s", e)

try:
    from suiagent.api.v1 import sui_rpc as v1_sui_rpc
    v1_router.include_router(v1_sui_rpc.router, prefix="/sui", tags=["v1-sui-rpc"])
except ImportError as e:
    logger.warning("Failed to import v1/sui_rpc: %s", e)

try:
    from suiagent.api.v1 import sui_send as v1_sui_send
    v1_router.include_router(v1_sui_send.router, prefix="/sui", tags=["v1-sui-send"])
except ImportError as e:
    logger.warning("Failed to import v1/sui_send: %s", e)

try:
    from suiagent.api.v1 import sui_delegations as v1_sui_delegations
    v1_router.include_router(v1_sui_delegations.router, prefix="/sui", tags=["v1-sui-delegations"])
except ImportError as e:
    logger.warning("Failed to import v1/sui_delegations: %s", e)

try:
    from suiagent.api.v1 import chain_interactions as v1_chain_interactions
    v1_router.include_router(v1_chain_interactions.router, tags=["v1-chain-interactions"])
except ImportError as e:
    logger.warning("Failed to import v1/chain_interactions: %s", e)

# ---------------------------------------------------------------------------
# v2 sub-routers (deferred heavy imports — see router_deferred.py)
# ---------------------------------------------------------------------------

v2_router = APIRouter(prefix="/v2")

# ---------------------------------------------------------------------------
# Mount versioned routers
# ---------------------------------------------------------------------------

api_router.include_router(v1_router)
api_router.include_router(v2_router)
logger.info("v1/v2 routers mounted on api_router: %d routes", len(v1_router.routes) + len(v2_router.routes))
