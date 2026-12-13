"""Connectors package: read-only data-source connectors and their registry."""
from .base import (
    Connector,
    ConnectorError,
    ReadOnlyConnectorMixin,
    ReadOnlyViolation,
    ResultSet,
    Schema,
    ValidatedQuery,
    check_execution_bounds,
    ensure_read_only,
    validate_read_only,
)
from .registry import REGISTRY, ConnectorRegistry

__all__ = [
    "Connector",
    "ConnectorError",
    "ConnectorRegistry",
    "REGISTRY",
    "ReadOnlyConnectorMixin",
    "ReadOnlyViolation",
    "ResultSet",
    "Schema",
    "ValidatedQuery",
    "check_execution_bounds",
    "ensure_read_only",
    "validate_read_only",
]
