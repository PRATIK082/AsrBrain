"""Bounded budgets for agent tool execution.

Every agent run carries a budget (max steps and max cost). Tools charge against it
before running; when the budget is exhausted the tool returns a structured
``budget_exhausted`` result instead of executing. Costs are advisory units, not
money -- they let a run cap expensive operations (LLM calls, graph traversals).
"""
from __future__ import annotations

import threading
import time
from dataclasses import dataclass, field
from typing import Any


@dataclass
class Budget:
    max_steps: int = 8
    max_cost: float = 10.0
    spent_steps: int = 0
    spent_cost: float = 0.0
    _lock: threading.Lock = field(default_factory=threading.Lock, repr=False, compare=False)

    def remaining_steps(self) -> int:
        return max(0, self.max_steps - self.spent_steps)

    def remaining_cost(self) -> float:
        return max(0.0, self.max_cost - self.spent_cost)

    def can_afford(self, *, steps: int = 1, cost: float = 0.0) -> bool:
        with self._lock:
            if self.spent_steps + steps > self.max_steps:
                return False
            if self.spent_cost + cost > self.max_cost + 1e-9:
                return False
            return True

    def charge(self, *, steps: int = 1, cost: float = 0.0) -> None:
        with self._lock:
            self.spent_steps += steps
            self.spent_cost += cost

    def exhausted(self) -> bool:
        return self.remaining_steps() <= 0 or self.remaining_cost() <= 0

    def snapshot(self) -> dict[str, Any]:
        return {
            "max_steps": self.max_steps,
            "max_cost": self.max_cost,
            "spent_steps": self.spent_steps,
            "spent_cost": round(self.spent_cost, 4),
            "remaining_steps": self.remaining_steps(),
            "remaining_cost": round(self.remaining_cost(), 4),
        }

    # Aliases used by some callers / tests.
    @property
    def steps(self) -> int:
        return self.spent_steps

    @property
    def cost(self) -> float:
        return self.spent_cost


# Back-compat alias.
ToolBudget = Budget


def default_budget(max_steps: int = 8, max_cost: float = 10.0) -> Budget:
    return Budget(max_steps=max_steps, max_cost=max_cost)
