"""Shared pytest configuration for the AsrBrain test suite."""
from __future__ import annotations


def pytest_configure(config) -> None:
    """Register the custom markers used by the test suite (spec 001)."""
    config.addinivalue_line("markers", "contract: contract tests for API/connector interfaces")
    config.addinivalue_line("markers", "integration: end-to-end integration tests")
    config.addinivalue_line("markers", "slow: tests that take noticeably longer to run")
