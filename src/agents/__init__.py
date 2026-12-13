"""Compatibility shim (plural) for src.agent."""
from src.agent import *  # noqa: F401,F403
from src.agent.budget import *  # noqa: F401,F403
from src.agent.trace import *  # noqa: F401,F403
from src.agent.tools import *  # noqa: F401,F403

try:
    from src.agent.budget import Budget, ToolBudget, default_budget  # noqa: F401
    from src.agent.trace import ToolTrace, ToolTraceEntry  # noqa: F401
    from src.agent.tools import spec_lookup, code_search  # noqa: F401
except Exception:
    pass
