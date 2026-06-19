"""Database models for SuiAgent (standalone local deployment)."""

from suiagent.services.database.models.agent_memory import (
    AgentEpisode,
    AgentFact,
    AgentProcedure,
)
from suiagent.services.database.models.identity_stub import (
    UserStub,
    WorkspaceStub,
)
from suiagent.services.database.models.cron import (
    CronExecutionModel,
    CronJobModel,
    CronJobRead,
)
from suiagent.services.database.models.workflow_execution import (
    WorkflowExecution,
    WorkflowExecutionRead,
)
from suiagent.services.database.models.base import (
    BaseModel,
    SoftDeleteMixin,
    TimestampMixin,
    UUIDMixin,
    utc_now,
)
from suiagent.services.database.models.file import (
    File,
    FileCreate,
    FileRead,
    FileStatus,
    FileType,
    FileUpdate,
)
from suiagent.services.database.models.flow import (
    Flow,
    FlowCreate,
    FlowRead,
    FlowStatus,
    FlowType,
    FlowUpdate,
    FlowVersion,
)
from suiagent.services.database.models.folder import (
    Folder,
    FolderCreate,
    FolderProjectUpdate,
    FolderRead,
    FolderUpdate,
)
from suiagent.services.database.models.coding_project import (
    CodingProject,
    CodingProjectCreate,
    CodingProjectRead,
    CodingProjectRuntimeKind,
    CodingProjectStatus,
    CodingProjectUpdate,
)
from suiagent.services.database.models.canvas import (
    CanvasContentType,
    CanvasDocument,
)
from suiagent.services.database.models.delegation import (
    DelegationCreate,
    DelegationRead,
    DelegationRecord,
    DelegationUpdate,
)
from suiagent.services.database.models.chain_interaction import (
    ChainInteraction,
    ChainInteractionCreate,
    ChainInteractionRead,
)
from suiagent.services.database.models.message import (
    ChatSession,
    Message,
    MessageCreate,
    MessageRead,
    MessageRole,
    MessageStatus,
    SessionCreate,
    SessionRead,
)
from suiagent.services.database.models.task import (
    Task,
    TaskContext,
    TaskCreate,
    TaskPriority,
    TaskRead,
    TaskStatus,
    TaskType,
    TaskUpdate,
    create_task_state_base,
    generate_task_id,
    is_terminal_task_status,
)

__all__ = [
    # Agent memory
    "AgentEpisode",
    "AgentFact",
    "AgentProcedure",
    # Identity stubs
    "UserStub",
    "WorkspaceStub",
    # Cron
    "CronJobModel",
    "CronExecutionModel",
    "CronJobRead",
    # Workflow execution
    "WorkflowExecution",
    "WorkflowExecutionRead",
    # Base
    "BaseModel",
    "TimestampMixin",
    "UUIDMixin",
    "SoftDeleteMixin",
    "utc_now",
    # Flow
    "Flow",
    "FlowVersion",
    "FlowStatus",
    "FlowType",
    "FlowCreate",
    "FlowUpdate",
    "FlowRead",
    # Canvas
    "CanvasContentType",
    "CanvasDocument",
    # Message
    "Message",
    "ChatSession",
    "MessageRole",
    "MessageStatus",
    "MessageCreate",
    "MessageRead",
    "SessionCreate",
    "SessionRead",
    # Task
    "Task",
    "TaskContext",
    "TaskStatus",
    "TaskPriority",
    "TaskType",
    "TaskCreate",
    "TaskUpdate",
    "TaskRead",
    "is_terminal_task_status",
    "generate_task_id",
    "create_task_state_base",
    # File
    "File",
    "FileType",
    "FileStatus",
    "FileCreate",
    "FileUpdate",
    "FileRead",
    # Folder
    "Folder",
    "FolderCreate",
    "FolderUpdate",
    "FolderProjectUpdate",
    "FolderRead",
    # Coding Project
    "CodingProject",
    "CodingProjectCreate",
    "CodingProjectRead",
    "CodingProjectRuntimeKind",
    "CodingProjectStatus",
    "CodingProjectUpdate",
    # Delegation
    "DelegationRecord",
    "DelegationCreate",
    "DelegationRead",
    "DelegationUpdate",
    # Chain Interaction
    "ChainInteraction",
    "ChainInteractionCreate",
    "ChainInteractionRead",
]
