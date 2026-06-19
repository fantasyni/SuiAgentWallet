"""Concrete :class:`TaskHandler` implementations for each :class:`TaskType`.

Each module in this package exports exactly one handler class; they are
registered with the :class:`TaskManager` during startup via
:mod:`suiagent.tasks.registration`.
"""

from __future__ import annotations

from suiagent.tasks.handlers.agent_handler import AgentTaskHandler
from suiagent.tasks.handlers.batch_handler import BatchTaskHandler
from suiagent.tasks.handlers.shell_handler import ShellTaskHandler
from suiagent.tasks.handlers.tool_handler import ToolTaskHandler
from suiagent.tasks.handlers.workflow_handler import WorkflowTaskHandler

__all__ = [
    "AgentTaskHandler",
    "BatchTaskHandler",
    "ShellTaskHandler",
    "ToolTaskHandler",
    "WorkflowTaskHandler",
]
