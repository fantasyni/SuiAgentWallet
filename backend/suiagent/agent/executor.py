"""Agent-layer re-exports.

Historically ``suiagent.agent.executor`` housed a bespoke tool
dispatcher. It has since been collapsed into the single
:class:`suiagent.tools.executor.ToolExecutor` used by every entrypoint
(agents, subagents, plan-execute loops, workflow nodes). This module
survives purely as a stable import surface so downstream code keeps
working.

What lives here now:

* The unified tool-layer dispatcher
  (:class:`ToolExecutor`, :class:`ExecutionResult`,
  :class:`AggregatedResult`, :class:`ExecutorToolCall`,
  :func:`get_executor`).
* The agent-side result / recovery helpers
  (:class:`ResultProcessor`, :class:`ErrorRecovery`).
* The canonical :class:`ToolUseContext` and the new
  :class:`QueryEngine` / :func:`query` entry points.
* The sub-agent fork surface (:func:`fork_subagent`,
  :class:`AgentTool`).
* Tool-layer error types (:class:`ToolExecutionError`,
  :class:`ToolTimeoutError`, :class:`ToolValidationError`).

.. note::
    Prefer importing from the canonical modules in new code:
    ``suiagent.tools.executor`` for dispatching,
    ``suiagent.agent.query_engine`` for the turn loop,
    ``suiagent.agent.subagent`` for sub-agent forking,
    ``suiagent.agent.recovery`` for result / error helpers.
    The aliases in this module are kept only to avoid breaking
    existing ``from suiagent.agent.executor import X`` lines.
"""

from __future__ import annotations

from suiagent.agent.query import QueryParams, query
from suiagent.agent.query_engine import QueryEngine, QueryEngineConfig, SDKMessage
from suiagent.agent.recovery import ErrorRecovery, RecoveryHandler, ResultProcessor
from suiagent.agent.subagent import AgentTool, fork_subagent
from suiagent.agent.tool_use_context import ToolUseContext
from suiagent.agent.transitions import (
    Continue,
    ContinueReason,
    Terminal,
    TerminalReason,
)
from suiagent.exceptions.tool import (
    ToolExecutionError,
    ToolTimeoutError,
    ToolValidationError,
)
from suiagent.tools.executor import (
    AggregatedResult,
    ExecutionResult,
    ToolCall as ExecutorToolCall,
    ToolExecutor,
    get_executor,
)

__all__ = [
    # Dispatch
    "ToolExecutor",
    "ExecutionResult",
    "AggregatedResult",
    "ExecutorToolCall",
    "get_executor",
    # Recovery / normalisation
    "ResultProcessor",
    "ErrorRecovery",
    "RecoveryHandler",
    # Query loop surface
    "QueryEngine",
    "QueryEngineConfig",
    "SDKMessage",
    "QueryParams",
    "query",
    "ToolUseContext",
    "Terminal",
    "TerminalReason",
    "Continue",
    "ContinueReason",
    # Sub-agent delegation
    "fork_subagent",
    "AgentTool",
    # Errors
    "ToolExecutionError",
    "ToolTimeoutError",
    "ToolValidationError",
]
