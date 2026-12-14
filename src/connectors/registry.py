"""Connector registry: family -> read-only connector implementation."""
from __future__ import annotations

from .base import Connector, ReadOnlyViolation


class ConnectorRegistry:
    """In-process registry of connector families (mirrors the tool registry)."""

    def __init__(self) -> None:
        self._connectors: dict[str, Connector] = {}

    def register(self, connector: Connector) -> Connector:
        family = (getattr(connector, "family", "") or "").strip().lower()
        if not family:
            raise ValueError("connector family must not be empty")
        if getattr(connector, "read_only", None) is not True:
            raise ReadOnlyViolation(f"connector {family!r} must declare read_only=True")
        if family in self._connectors:
            raise ValueError(f"connector already registered: {family}")
        self._connectors[family] = connector
        return connector

    def get(self, family: str) -> Connector | None:
        return self._connectors.get((family or "").strip().lower())

    def list(self) -> list[str]:
        return sorted(self._connectors)


REGISTRY = ConnectorRegistry()
