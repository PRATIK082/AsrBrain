"""Read-only connector validation regression tests (T017).

Covers the review findings: dialect-aware string escaping, MySQL executable
comments, side-effecting read functions, EXPLAIN ANALYZE and connection-level
read-only session statements.
"""
from __future__ import annotations

import pytest

from src.connectors.base import (
    READ_ONLY_KINDS,
    ReadOnlyConnectorMixin,
    ReadOnlyViolation,
    read_only_session_statements,
    validate_read_only,
)


@pytest.mark.parametrize("family", ["postgres", "sqlite", "duckdb", "sqlserver"])
def test_backslash_quote_cannot_hide_multiple_statements(family: str) -> None:
    # These engines do not escape a quote with a backslash: the string ends at
    # the quote and the DROP is a second statement.
    with pytest.raises(ReadOnlyViolation):
        validate_read_only("SELECT 'a\\' ; DROP TABLE x; --'", family=family)


def test_mysql_executable_comment_rejected() -> None:
    with pytest.raises(ReadOnlyViolation):
        validate_read_only("SELECT 1 /*!50000 ; DROP TABLE x */", family="mysql")


def test_mysql_plain_comment_and_string_still_accepted() -> None:
    plain = validate_read_only("SELECT 1 /* plain comment */", family="mysql")
    assert plain.kind == "select"
    quoted = validate_read_only("SELECT '/*! not a comment */'", family="mysql")
    assert quoted.kind == "select"


@pytest.mark.parametrize(
    ("query", "family"),
    [
        ("SELECT load_extension('evil')", "sqlite"),
        ("SELECT nextval('seq')", "postgres"),
        ("SELECT setval('seq', 1)", "postgres"),
        ("SELECT pg_terminate_backend(123)", "postgres"),
        ("EXPLAIN ANALYZE SELECT pg_sleep(1)", "postgres"),
        ("EXPLAIN ANALYZE SELECT 1", "mysql"),
    ],
)
def test_side_effecting_reads_rejected(query: str, family: str) -> None:
    with pytest.raises(ReadOnlyViolation):
        validate_read_only(query, family=family)


@pytest.mark.parametrize(
    ("query", "family", "kind"),
    [
        ("SELECT 1", "postgres", "select"),
        ("SELECT * FROM t WHERE id = 1", "sqlite", "select"),
        ("EXPLAIN SELECT 1", "postgres", "explain"),
        ("EXPLAIN SELECT 1", "mysql", "explain"),
        ("MATCH (n) RETURN n", "neo4j", "cypher_read"),
        ('find({"a": 1})', "mongodb", "find"),
        ("GET key", "redis", "select"),
    ],
)
def test_legitimate_reads_accepted(query: str, family: str, kind: str) -> None:
    vq = validate_read_only(query, family=family)
    assert vq.kind == kind
    assert vq.kind in READ_ONLY_KINDS


class _RecordingCursor:
    def __init__(self) -> None:
        self.statements: list[str] = []

    def execute(self, sql: str) -> object:
        self.statements.append(sql)
        return self


class _SqliteConnector(ReadOnlyConnectorMixin):
    family = "sqlite"


class _PostgresConnector(ReadOnlyConnectorMixin):
    family = "postgres"


class _MongoConnector(ReadOnlyConnectorMixin):
    family = "mongodb"


def test_sqlite_connection_is_read_only() -> None:
    cursor = _RecordingCursor()
    _SqliteConnector()._apply_read_only_session(cursor)
    assert cursor.statements == ["PRAGMA query_only = ON"]


def test_postgres_connection_is_read_only() -> None:
    cursor = _RecordingCursor()
    _PostgresConnector()._apply_read_only_session(cursor)
    assert cursor.statements == ["SET TRANSACTION READ ONLY"]


def test_family_without_session_statement() -> None:
    assert read_only_session_statements("mongodb") == ()
    cursor = _RecordingCursor()
    _MongoConnector()._apply_read_only_session(cursor)
    assert cursor.statements == []


def test_mixin_validate_uses_family_dialect() -> None:
    with pytest.raises(ReadOnlyViolation):
        _PostgresConnector().validate("SELECT 'a\\' ; DROP TABLE x; --'")
