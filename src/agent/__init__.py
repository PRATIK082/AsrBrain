"""Agent tools scaffold: bounded tools with budgets and trace."""
from .budget import Budget, ToolBudget, default_budget
from .trace import ToolTrace, ToolTraceEntry
from .tools import spec_lookup, code_search, spec_search, code_lookup

__all__ = ["Budget", "ToolBudget", "default_budget", "ToolTrace", "ToolTraceEntry",
           "spec_lookup", "code_search", "spec_search", "code_lookup"]
