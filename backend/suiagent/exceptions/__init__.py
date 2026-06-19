"""Exception hierarchy for SuiAgent."""

from suiagent.exceptions.auth import (
    AuthenticationError,
    AuthorizationError,
    InsufficientPermissionsError,
    InvalidTokenError,
    TokenExpiredError,
)
from suiagent.exceptions.base import (
    ConfigurationError,
    ResourceConflictError,
    ResourceNotFoundError,
    ValidationError,
    SuiAgentError,
)
from suiagent.exceptions.llm import (
    LLMRateLimitError,
    LLMServiceError,
    LLMTimeoutError,
    ModelNotFoundError,
)
from suiagent.exceptions.rule import (
    RuleError,
    RuleEvaluationError,
    RuleLoadError,
    RuleSetNotFoundError,
    RuleValidationError,
)
from suiagent.exceptions.tool import (
    ToolExecutionError,
    ToolNotFoundError,
    ToolTimeoutError,
    ToolValidationError,
)
from suiagent.exceptions.workflow import (
    WorkflowError,
    WorkflowNodeError,
    WorkflowTimeoutError,
    WorkflowValidationError,
)

__all__ = [
    "AuthenticationError",
    "AuthorizationError",
    "ConfigurationError",
    "InsufficientPermissionsError",
    "InvalidTokenError",
    "LLMRateLimitError",
    "LLMServiceError",
    "LLMTimeoutError",
    "ModelNotFoundError",
    "ResourceConflictError",
    "ResourceNotFoundError",
    "RuleError",
    "RuleEvaluationError",
    "RuleLoadError",
    "RuleSetNotFoundError",
    "RuleValidationError",
    "TokenExpiredError",
    "ToolExecutionError",
    "ToolNotFoundError",
    "ToolTimeoutError",
    "ToolValidationError",
    "ValidationError",
    "SuiAgentError",
    "WorkflowError",
    "WorkflowNodeError",
    "WorkflowTimeoutError",
    "WorkflowValidationError",
]
