"""Context management for the agent runtime.

Typed sources, cost-function budgeting, and attachments-first rendering.
The :class:`ContextManager` is the single entry point for per-turn
context assembly.
"""

from suiagent.context.artifact_error_tracker import ArtifactErrorTracker
from suiagent.context.budget import MinimiseResult, minimise
from suiagent.context.cache import SourceCache
from suiagent.context.file_state import FileState
from suiagent.context.ledger import ContextLedger, LedgerRow
from suiagent.context.manager import ContextManager
from suiagent.context.recipe import ContextRecipe, RecipeEntry, get_recipe
from suiagent.context.sources.base import ContextSource, ResolveContext
from suiagent.context.types import (
    AttachmentKind,
    ContextBlock,
    ContextScope,
    EnvironmentSnapshot,
    FileReadRecord,
    ProjectMemoryOrigin,
    ProjectMemorySource,
    RenderTarget,
    TurnContext,
    WorkingSetEntry,
)
from suiagent.context.working_set import WorkingSet

__all__ = [
    "ArtifactErrorTracker",
    "AttachmentKind",
    "ContextBlock",
    "ContextLedger",
    "ContextManager",
    "ContextRecipe",
    "ContextScope",
    "ContextSource",
    "EnvironmentSnapshot",
    "FileReadRecord",
    "FileState",
    "LedgerRow",
    "MinimiseResult",
    "ProjectMemoryOrigin",
    "ProjectMemorySource",
    "RecipeEntry",
    "RenderTarget",
    "ResolveContext",
    "SourceCache",
    "TurnContext",
    "WorkingSet",
    "WorkingSetEntry",
    "get_recipe",
    "minimise",
]
