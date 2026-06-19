"""Workflow engine package.

Modular architecture:

- :mod:`suiagent.workflow.io` — typed primitives, schema, node-output
  envelope, validation, (de)serialization. Single canonical schema —
  no version migration layer.
- :mod:`suiagent.workflow.nodes` — abstract :class:`WorkflowNode` base,
  registry, extension/plugin contract, filesystem + entrypoint loader,
  hot-reload watcher, node replacement registry, and built-in nodes.
- :mod:`suiagent.workflow.engine` — async :class:`WorkflowExecutor`,
  dynamic-prompt scheduler, cache strategies + cross-worker provider,
  progress/event registry, structured error taxonomy.
- :mod:`suiagent.workflow.queue` — pluggable prompt queue (in-memory).
- :mod:`suiagent.workflow.worker` — long-lived worker loop consuming
  the queue and driving the executor.
- :mod:`suiagent.workflow.server` — FastAPI router, WebSocket handlers,
  event bus, prompt hooks, pydantic request/response schemas.
- :mod:`suiagent.workflow.services` — DB-backed
  :class:`WorkflowService` used by the application layer.
- :mod:`suiagent.workflow.registry` — flow document registry backed
  by the ``flows`` table.

Runtime data models (``WorkflowState``, ``WorkflowResult``, ``WorkflowDefinition``,
``NodeExecutionResult``, etc.) live in :mod:`suiagent.workflow.base`
and are re-exported here for consumers that want a flat import path.
"""

from __future__ import annotations

from suiagent.workflow.base import (
    BranchCondition,
    ConditionExpression,
    ConditionOperator,
    EdgeType,
    NodeExecutionResult,
    NodeType,
    ParallelBranch,
    WorkflowDefinition,
    WorkflowEdge,
    WorkflowInput,
    WorkflowOutput,
    WorkflowResult,
    WorkflowState,
    WorkflowStatus,
)
from suiagent.workflow.engine import (
    BaseCache,
    BasicCache,
    CacheProvider,
    CacheSet,
    DependencyCycleError,
    DynamicPrompt,
    ExecutionList,
    HierarchicalCache,
    LRUCache,
    NodeExecutionError,
    NodeRunner,
    ProgressEvent,
    ProgressRegistry,
    TopologicalSort,
    ValidationError,
    WorkflowEngineError,
    WorkflowExecutor,
    build_cache_set,
)
from suiagent.workflow.registry import FlowWorkflowRegistry
from suiagent.workflow.services import WorkflowService
from suiagent.workflow.io import (
    IO,
    Hidden,
    HiddenHolder,
    NodeOutput,
    Schema,
    WorkflowDocument,
    export,
    graph_hash,
    load,
    to_json,
    to_yaml,
    validate,
)
from suiagent.workflow.nodes import (
    HotReloader,
    NodeExtension,
    NodeRegistry,
    NodeReplaceRegistry,
    NodeReplacement,
    WorkflowNode,
    bootstrap,
    get_registry,
    get_replace_registry,
)
from suiagent.workflow.queue import (
    InMemoryPromptQueue,
    PromptHistoryEntry,
    PromptItem,
    PromptQueue,
)

__all__ = [
    # IO
    "IO",
    "Hidden",
    "HiddenHolder",
    "NodeOutput",
    "Schema",
    "WorkflowDocument",
    "export",
    "graph_hash",
    "load",
    "to_json",
    "to_yaml",
    "validate",
    # Nodes
    "HotReloader",
    "NodeExtension",
    "NodeRegistry",
    "NodeReplaceRegistry",
    "NodeReplacement",
    "WorkflowNode",
    "bootstrap",
    "get_registry",
    "get_replace_registry",
    # Engine
    "BaseCache",
    "BasicCache",
    "CacheProvider",
    "CacheSet",
    "DependencyCycleError",
    "DynamicPrompt",
    "ExecutionList",
    "HierarchicalCache",
    "LRUCache",
    "NodeExecutionError",
    "NodeRunner",
    "ProgressEvent",
    "ProgressRegistry",
    "TopologicalSort",
    "ValidationError",
    "WorkflowEngineError",
    "WorkflowExecutor",
    "build_cache_set",
    # Queue
    "InMemoryPromptQueue",
    "PromptHistoryEntry",
    "PromptItem",
    "PromptQueue",
    # Services / registry
    "FlowWorkflowRegistry",
    "WorkflowService",
    # Legacy types (from suiagent.workflow.base)
    "BranchCondition",
    "ConditionExpression",
    "ConditionOperator",
    "EdgeType",
    "NodeExecutionResult",
    "NodeType",
    "ParallelBranch",
    "WorkflowDefinition",
    "WorkflowEdge",
    "WorkflowInput",
    "WorkflowOutput",
    "WorkflowResult",
    "WorkflowState",
    "WorkflowStatus",
]
