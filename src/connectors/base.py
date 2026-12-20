"""Connector contract for read-only data sources (contracts/adapters.md).

Every connector is read-only. The protocol itself is structural, so the
enforcement lives in :func:`validate_read_only` (single read statement only),
:func:`ensure_read_only` (re-check before execution) and
:class:`ReadOnlyConnectorMixin` (wires both into ``validate``/``execute``).
Dialect-specific validators may build on this baseline, but must never relax it.
"""
from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Protocol

DEFAULT_ROW_LIMIT = 1000
MAX_ROW_LIMIT = 10_000
DEFAULT_TIMEOUT_S = 30.0
MAX_TIMEOUT_S = 120.0

#: ValidatedQuery kinds that never write (contracts/adapters.md).
READ_ONLY_KINDS: tuple[str, ...] = ("select", "explain", "find", "cypher_read")

#: Session statements that put a connection into read-only mode. Applied by
#: connectors right after connecting, as defence in depth on top of query
#: validation (SQLite and PostgreSQL are the explicit contract examples).
READ_ONLY_SESSION_SQL: dict[str, tuple[str, ...]] = {
    "sqlite": ("PRAGMA query_only = ON",),
    "postgres": ("SET TRANSACTION READ ONLY",),
    "redshift": ("SET TRANSACTION READ ONLY",),
    "mysql": ("SET TRANSACTION READ ONLY",),
    "oracle": ("SET TRANSACTION READ ONLY",),
}


def read_only_session_statements(family: str) -> tuple[str, ...]:
    """Return the read-only session statements for *family* (may be empty)."""
    return READ_ONLY_SESSION_SQL.get((family or "").strip().lower(), ())


class ConnectorError(RuntimeError):
    """Base error for connector operations."""


class ReadOnlyViolation(ConnectorError):
    """Raised when a query is not a single read statement."""


@dataclass
class Schema:
    """Introspected schema of a connected data source (Connector.schema_cache)."""

    family: str = ""
    tables: list[str] = field(default_factory=list)
    collections: list[str] = field(default_factory=list)
    labels: list[str] = field(default_factory=list)
    columns: dict[str, list[str]] = field(default_factory=dict)
    introspected_at: str = ""

    def to_dict(self) -> dict:
        return {"family": self.family, "tables": self.tables,
                "collections": self.collections, "labels": self.labels,
                "columns": self.columns, "introspected_at": self.introspected_at}


@dataclass(frozen=True)
class ValidatedQuery:
    """A query that passed read-only validation."""

    query: str
    kind: str
    params: dict = field(default_factory=dict)
    limit: int = DEFAULT_ROW_LIMIT

    def __post_init__(self) -> None:
        if not self.query.strip():
            raise ValueError("query must not be empty")
        if self.kind not in READ_ONLY_KINDS:
            raise ValueError(f"unsupported query kind: {self.kind!r}")
        if not 0 < self.limit <= MAX_ROW_LIMIT:
            raise ValueError(f"limit must be between 1 and {MAX_ROW_LIMIT}")


@dataclass
class ResultSet:
    """Rows returned by a connector, always capped and timed."""

    rows: list[dict] = field(default_factory=list)
    columns: list[str] = field(default_factory=list)
    truncated: bool = False
    elapsed_ms: int = 0


class Connector(Protocol):
    """Structural contract for data-source connectors (always read-only)."""

    family: str
    read_only: bool  # must be True; enforced by the registry and mixin

    def test(self, dsn_ref: str) -> bool: ...
    def introspect(self, dsn_ref: str) -> Schema: ...
    def validate(self, query: str) -> ValidatedQuery: ...
    def execute(self, dsn_ref: str, vq: ValidatedQuery, timeout_s: float,
                row_limit: int) -> ResultSet: ...


# Families from data-model.md, grouped by query dialect.
_SQL_FAMILIES = frozenset({"postgres", "mysql", "sqlserver", "oracle", "sqlite",
                           "duckdb", "snowflake", "bigquery", "databricks",
                           "redshift", "odbc"})
_CYPHER_FAMILIES = frozenset({"neo4j", "memgraph", "age", "arangodb"})
_MONGO_FAMILIES = frozenset({"mongodb"})

_SQL_READ_LEADERS = frozenset({"select", "with", "explain", "show", "describe",
                               "desc", "values", "table"})
_CYPHER_READ_LEADERS = frozenset({"match", "optional", "unwind", "return", "with",
                                  "explain", "show", "profile"})
_MONGO_READ_LEADERS = frozenset({"find", "aggregate", "count", "distinct", "db",
                                 "explain", "getmore"})
_KV_READ_LEADERS = frozenset({"get", "mget", "hget", "hgetall", "hmget", "lrange",
                              "llen", "smembers", "sismember", "zrange", "zscore",
                              "exists", "ttl", "scan", "keys", "info", "dbsize",
                              "type", "search", "query", "head"})

_READ_LEADERS: dict[str, frozenset[str]] = {
    "sql": _SQL_READ_LEADERS,
    "cypher": _CYPHER_READ_LEADERS,
    "mongo": _MONGO_READ_LEADERS,
    "generic": (_SQL_READ_LEADERS | _CYPHER_READ_LEADERS | _MONGO_READ_LEADERS
                | _KV_READ_LEADERS),
}

# Any of these tokens anywhere in the statement means the query can write.
_WRITE_TOKENS = frozenset({
    # SQL DDL / DML / session
    "insert", "update", "delete", "drop", "create", "alter", "truncate", "merge",
    "grant", "revoke", "attach", "detach", "vacuum", "reindex", "load", "copy",
    "into", "outfile", "dumpfile", "call", "execute", "exec", "set", "remove",
    "foreach", "commit", "rollback", "savepoint", "begin", "lock", "unlock",
    # document / key-value stores
    "insertone", "insertmany", "updateone", "updatemany", "replaceone",
    "deleteone", "deletemany", "findandmodify", "findoneandupdate",
    "findoneanddelete", "findoneandreplace", "bulkwrite", "rename", "save",
    "createindex", "dropindex", "$out", "$merge",
})

_TOKEN_RE = re.compile(r"[A-Za-z_$][A-Za-z0-9_$]*")

#: String literals that use backslash to escape a quote, per family and quote.
#: Elsewhere (PostgreSQL/SQLite/SQL Server/Oracle defaults) a backslash is a
#: literal character and the quote still terminates the string.
_BACKSLASH_ESCAPES: dict[str, frozenset[str]] = {
    "mysql": frozenset({"'", '"'}),
    "bigquery": frozenset({"'", '"'}),
    "databricks": frozenset({"'", '"'}),
    "snowflake": frozenset({"'"}),
}
#: Families where ``E'...'`` strings additionally enable backslash escapes.
_E_STRING_FAMILIES = frozenset({"postgres", "duckdb", "redshift"})
#: Families where a double quote is a string literal (elsewhere an identifier).
_STRING_DQUOTE_FAMILIES = frozenset({"mysql", "bigquery", "databricks"})
#: Families where ``/*! ... */`` is executable, not a comment.
_EXECUTABLE_COMMENT_FAMILIES = frozenset({"mysql"})

#: Functions that read but also write or execute something outside the query.
_DENIED_FUNCTIONS = frozenset({
    # extension loading / filesystem
    "load_extension", "load_file", "writefile", "readfile", "lo_import",
    "lo_export", "pg_read_file", "pg_read_binary_file", "pg_ls_dir",
    "pg_stat_file", "pg_execute_server_program",
    # sequences / server control / DoS
    "nextval", "setval", "pg_terminate_backend", "pg_cancel_backend",
    "pg_reload_conf", "pg_rotate_logfile", "pg_sleep",
    # other dangerous built-ins / UDFs
    "dblink", "dblink_exec", "sys_exec", "sys_eval", "xp_cmdshell",
})
#: EXPLAIN modes that execute the statement instead of only planning it.
_DENIED_EXPLAIN_MODES = frozenset({"analyze", "analyse"})

#: Family -> sqlglot dialect name (``None``/missing means sqlglot's default).
_SQLGLOT_DIALECTS: dict[str, str] = {
    "postgres": "postgres",
    "mysql": "mysql",
    "sqlserver": "tsql",
    "oracle": "oracle",
    "sqlite": "sqlite",
    "duckdb": "duckdb",
    "snowflake": "snowflake",
    "bigquery": "bigquery",
    "databricks": "databricks",
    "redshift": "redshift",
}


def _dialect(family: str) -> str:
    key = (family or "").strip().lower()
    if key in _CYPHER_FAMILIES:
        return "cypher"
    if key in _MONGO_FAMILIES:
        return "mongo"
    if key in _SQL_FAMILIES:
        return "sql"
    return "generic"


def _is_identifier_char(ch: str) -> bool:
    return ch.isalnum() or ch in "_$"


def _scrub(query: str, *, dialect: str, family: str) -> str:
    """Blank out literals and comments so keyword scans cannot be fooled.

    ``--`` is a comment in SQL but a relationship in Cypher; ``//`` is the
    reverse. Comment styles and string escaping are therefore applied per
    dialect: a backslash only escapes a quote where that engine really uses
    it, otherwise ``'a\\'`` would hide a following statement. Quoted
    identifiers are kept (not blanked) so a denylisted function cannot hide
    inside ``"nextval"`` or ```nextval```.
    """
    family = (family or "").strip().lower()
    out: list[str] = []
    i, n = 0, len(query)
    # Only strip a comment style where it really is one for the dialect;
    # otherwise a "comment" could hide a write (e.g. ``--`` in Cypher).
    dash_comment = dialect == "sql"
    slash_comment = dialect in ("cypher", "mongo")
    while i < n:
        ch = query[i]
        nxt = query[i + 1] if i + 1 < n else ""
        if dash_comment and ch == "-" and nxt == "-":
            # MySQL requires whitespace after ``--``; without it the dashes
            # are operators and what follows still executes.
            if family == "mysql" and i + 2 < n and query[i + 2] not in " \t\r\n":
                out.append(ch)
                i += 1
                continue
            i += 2
            while i < n and query[i] not in "\r\n":
                i += 1
            out.append(" ")
        elif slash_comment and ch == "/" and nxt == "/":
            i += 2
            while i < n and query[i] not in "\r\n":
                i += 1
            out.append(" ")
        elif ch == "/" and nxt == "*":
            if (family in _EXECUTABLE_COMMENT_FAMILIES and i + 2 < n
                    and query[i + 2] == "!"):
                raise ReadOnlyViolation(
                    "MySQL executable comments (/*! ... */) are not allowed")
            i += 2
            while i < n and not (query[i] == "*" and i + 1 < n and query[i + 1] == "/"):
                i += 1
            i = min(i + 2, n)
            out.append(" ")
        elif ch in ("'", '"', "`"):
            quote = ch
            identifier = quote == "`" or (
                quote == '"' and dialect in ("sql", "generic")
                and family not in _STRING_DQUOTE_FAMILIES)
            backslash = quote in _BACKSLASH_ESCAPES.get(family, frozenset())
            if (quote == "'" and family in _E_STRING_FAMILIES and i > 0
                    and query[i - 1] in "Ee"
                    and (i < 2 or not _is_identifier_char(query[i - 2]))):
                backslash = True
            i += 1
            if identifier:
                # Keep identifier text so hidden function names stay visible.
                while i < n:
                    if query[i] == quote:
                        if i + 1 < n and query[i + 1] == quote:
                            out.append(quote)
                            i += 2
                            continue
                        i += 1
                        break
                    out.append(query[i])
                    i += 1
                out.append(" ")
                continue
            while i < n:
                if query[i] == quote:
                    if i + 1 < n and query[i + 1] == quote:
                        i += 2
                        continue
                    i += 1
                    break
                if query[i] == "\\" and backslash:
                    i += 2
                    continue
                i += 1
            out.append(" ")
        else:
            out.append(ch)
            i += 1
    return "".join(out)


def _check_sql_with_sqlglot(query: str, *, family: str) -> None:
    """Parse SQL with sqlglot when available and require one read statement.

    sqlglot is an optional runtime dependency: if it is not installed the
    hardened token scan in :func:`validate_read_only` remains authoritative.
    """
    try:
        import sqlglot
        from sqlglot import exp
        from sqlglot.errors import ErrorLevel, ParseError
    except ImportError:
        return
    dialect = _SQLGLOT_DIALECTS.get(family)
    try:
        statements = sqlglot.parse(query, read=dialect,
                                   error_level=ErrorLevel.RAISE)
    except ParseError as exc:
        raise ReadOnlyViolation(f"SQL parse error: {exc}") from exc
    except Exception as exc:  # sqlglot may raise non-ParseError on odd input
        raise ReadOnlyViolation(f"SQL parse error: {exc}") from exc
    parsed = [statement for statement in statements if statement is not None]
    if len(statements) != 1 or not parsed:
        raise ReadOnlyViolation("multi-statement queries are not allowed")
    expr = parsed[0]
    # exp.Explain exists in older sqlglot releases only; newer ones parse
    # EXPLAIN as a generic Command in some dialects. Reference it by name so
    # the check works across versions.
    explain_type = getattr(exp, "Explain", None)
    allowed = tuple(t for t in (exp.Query, explain_type, exp.Describe, exp.Show,
                                exp.Table, exp.Values) if t is not None)
    if isinstance(expr, exp.Command):
        head = str(expr.this or "").strip().upper()
        rest = (expr.text("expression") or "").strip()
        if head != "EXPLAIN" or not rest or rest.upper().startswith("ANALYZE"):
            raise ReadOnlyViolation("unsupported SQL command")
        try:
            inner = [s for s in sqlglot.parse(rest, read=dialect,
                                             error_level=ErrorLevel.RAISE)
                     if s is not None]
        except ParseError as exc:
            raise ReadOnlyViolation(f"SQL parse error: {exc}") from exc
        except Exception as exc:  # sqlglot may raise non-ParseError on odd input
            raise ReadOnlyViolation(f"SQL parse error: {exc}") from exc
        if len(inner) != 1:
            raise ReadOnlyViolation("multi-statement queries are not allowed")
        expr = inner[0]
        if isinstance(expr, exp.Command):
            raise ReadOnlyViolation("unsupported SQL command")
    if explain_type is not None and isinstance(expr, explain_type) and expr.args.get("analyze"):
        raise ReadOnlyViolation("EXPLAIN ANALYZE is not allowed")
    if not isinstance(expr, allowed):
        raise ReadOnlyViolation(f"not a read statement: {type(expr).__name__}")
    write_types = tuple(
        getattr(exp, name) for name in
        ("Insert", "Update", "Delete", "Merge", "Create", "Drop", "Alter",
         "TruncateTable", "Copy", "Grant", "Revoke")
        if hasattr(exp, name)
    )
    for node in expr.walk():
        if write_types and isinstance(node, write_types):
            raise ReadOnlyViolation(
                f"write operation not allowed: {type(node).__name__}")
        name = ""
        if isinstance(node, exp.Anonymous):
            name = str(node.name).lower()
        elif isinstance(node, exp.Func):
            name = node.sql_name().lower()
        if name in _DENIED_FUNCTIONS:
            raise ReadOnlyViolation(f"function not allowed: {name}")


def _query_kind(first: str, dialect: str) -> str:
    if first == "explain":
        return "explain"
    if dialect == "mongo":
        return "find"
    if dialect == "cypher":
        return "cypher_read"
    if first in _MONGO_READ_LEADERS:
        return "find"
    if first in {"match", "unwind", "optional", "return", "profile"}:
        return "cypher_read"
    return "select"


def validate_read_only(query: str, *, family: str = "", limit: int = DEFAULT_ROW_LIMIT,
                       max_limit: int = MAX_ROW_LIMIT) -> ValidatedQuery:
    """Return a :class:`ValidatedQuery` or raise :class:`ReadOnlyViolation`.

    Rejects empty input, multi-statement input, statements that do not start
    with a read operation, and any statement containing a write token.
    """
    if not isinstance(query, str) or not query.strip():
        raise ReadOnlyViolation("empty query")
    if limit <= 0:
        raise ValueError("limit must be positive")
    if max_limit <= 0:
        raise ValueError("max_limit must be positive")

    dialect = _dialect(family)
    statements = [part for part in _scrub(query, dialect=dialect,
                                         family=family).split(";")
                  if part.strip()]
    if not statements:
        raise ReadOnlyViolation("empty query")
    if len(statements) > 1:
        raise ReadOnlyViolation("multi-statement queries are not allowed")

    tokens = _TOKEN_RE.findall(statements[0].lower())
    if not tokens:
        raise ReadOnlyViolation("query has no statement")
    if tokens[0] not in _READ_LEADERS[dialect]:
        raise ReadOnlyViolation(f"not a read statement: {tokens[0]!r}")
    forbidden = sorted(_WRITE_TOKENS.intersection(tokens))
    if forbidden:
        raise ReadOnlyViolation(f"write operation not allowed: {', '.join(forbidden)}")
    denied = sorted(_DENIED_FUNCTIONS.intersection(tokens))
    if denied:
        raise ReadOnlyViolation(f"function not allowed: {', '.join(denied)}")
    if tokens[0] == "explain" and _DENIED_EXPLAIN_MODES.intersection(tokens):
        raise ReadOnlyViolation("EXPLAIN ANALYZE is not allowed")
    if dialect == "sql":
        _check_sql_with_sqlglot(query, family=(family or "").strip().lower())

    return ValidatedQuery(query=query.strip(), kind=_query_kind(tokens[0], dialect),
                          limit=min(limit, max_limit))


def ensure_read_only(vq: ValidatedQuery, *, family: str = "",
                     max_limit: int = MAX_ROW_LIMIT) -> ValidatedQuery:
    """Re-check a ValidatedQuery right before execution (defence in depth)."""
    if vq.kind not in READ_ONLY_KINDS:
        raise ReadOnlyViolation(f"unsupported query kind: {vq.kind!r}")
    if not 0 < vq.limit <= max_limit:
        raise ReadOnlyViolation(f"limit {vq.limit} exceeds connector cap {max_limit}")
    validate_read_only(vq.query, family=family, limit=vq.limit, max_limit=max_limit)
    return vq


def check_execution_bounds(vq: ValidatedQuery, timeout_s: float,
                           row_limit: int) -> tuple[float, int]:
    """Validate timeout/row caps and return the effective (timeout, row limit)."""
    if not 0 < timeout_s <= MAX_TIMEOUT_S:
        raise ValueError(f"timeout_s must be in (0, {MAX_TIMEOUT_S}]")
    if not 0 < row_limit <= MAX_ROW_LIMIT:
        raise ValueError(f"row_limit must be in (0, {MAX_ROW_LIMIT}]")
    return timeout_s, min(row_limit, vq.limit)


class _ExecutableCursor(Protocol):
    def execute(self, sql: str) -> object: ...


class ReadOnlyConnectorMixin:
    """Read-only enforcement shared by concrete connectors.

    Subclasses declare ``family``, implement ``test``/``introspect`` and
    ``_execute``; ``validate`` and ``execute`` are provided here and reject
    anything that is not a single read statement.
    """

    family: str = ""
    read_only: bool = True
    max_row_limit: int = MAX_ROW_LIMIT

    def __init_subclass__(cls, **kwargs: object) -> None:
        super().__init_subclass__(**kwargs)
        if getattr(cls, "read_only", True) is not True:
            raise ReadOnlyViolation(f"{cls.__name__}: connectors must be read-only")

    def validate(self, query: str) -> ValidatedQuery:
        return validate_read_only(query, family=self.family,
                                  max_limit=self.max_row_limit)

    def execute(self, dsn_ref: str, vq: ValidatedQuery, timeout_s: float,
                row_limit: int) -> ResultSet:
        if self.read_only is not True:
            raise ReadOnlyViolation(f"{type(self).__name__}: connector is not read-only")
        checked = ensure_read_only(vq, family=self.family, max_limit=self.max_row_limit)
        timeout_s, row_limit = check_execution_bounds(checked, timeout_s, row_limit)
        return self._execute(dsn_ref, checked, timeout_s, row_limit)

    def _apply_read_only_session(self, cursor: _ExecutableCursor) -> None:
        """Put an open connection into read-only mode before querying.

        ``_execute`` implementations must call this immediately after opening
        their connection/cursor (defence in depth: even a validation bypass
        cannot write on a read-only session).
        """
        for statement in read_only_session_statements(self.family):
            cursor.execute(statement)

    def _execute(self, dsn_ref: str, vq: ValidatedQuery, timeout_s: float,
                 row_limit: int) -> ResultSet:
        raise NotImplementedError
