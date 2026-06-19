"""SuiAgent CLI package.

Command groups:

**Local-first (no server process)** — ``chat`` / bare ``suiagent`` (interactive
``QueryEngine``-backed turns via :class:`~suiagent.agent.controller.AgentController`),
``init`` (``~/.suiagent``), ``rules``, ``skills``, ``models`` (``providers.yaml``),
``config`` (per-repo ``.suiagent/``), ``channels`` (runtime YAML), ``env``, ``clean``,
``prune``, ``doctor``, Alembic helpers (``migrate``, ``upgrade``, ``downgrade``).

**ASGI process** — ``run``, ``serve``, ``app`` (Uvicorn / Gunicorn for ``suiagent.main:app``).

**HTTP API clients** — ``workflows``, ``tasks``, ``chats``, ``cron``, ``templates``,
``webhooks`` (``SUIAGENT_API_URL``, optional ``SUIAGENT_API_KEY``).

**Background** — ``daemon`` (PID file under ``SUIAGENT_HOME``).

**Utilities** — ``execute`` (workflow run shortcut), ``shell`` (IPython / stdlib),
``version``, one-shot ``-m``.
"""

from suiagent.cli.http import CLIHttpClient, CLIHttpError, get_client
from suiagent.cli.main import cli, main
from suiagent.cli.utils import (
    console,
    create_table,
    format_bytes,
    format_duration,
    print_error,
    print_info,
    print_success,
    print_warning,
    prompt_confirm,
    prompt_text,
    status_badge,
)

__all__ = [
    "cli",
    "main",
    "console",
    "create_table",
    "format_bytes",
    "format_duration",
    "print_error",
    "print_info",
    "print_success",
    "print_warning",
    "prompt_confirm",
    "prompt_text",
    "status_badge",
    "CLIHttpClient",
    "CLIHttpError",
    "get_client",
]
