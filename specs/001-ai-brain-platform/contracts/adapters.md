# Adapter Contracts

Python `Protocol` classes (structural typing, no inheritance). Registration goes through the
existing registry pattern (`register(name, impl)` + capability lookup).

## SourceAdapter

```python
class SourceAdapter(Protocol):
    kind: str                      # "file" | "folder" | "archive" | "git" | "url" | "database"

    def can_handle(self, uri: str, hints: dict) -> bool: ...
    def snapshot(self, uri: str, options: dict) -> SourceSnapshot: ...
    # SourceSnapshot: uri, content_hash, version, files: list[FileEntry], metadata

class FileEntry(Protocol):
    path: str
    size: int
    mime: str
    stream: BinaryIO             # caller closes
```

Rules: snapshot is side-effect free; credentials come from `options["secret_ref"]` and are
never logged; the same uri + content yields the same `content_hash` (idempotent ingestion).

## ParserAdapter

```python
class ParserAdapter(Protocol):
    mime_types: tuple[str, ...]
    extensions: tuple[str, ...]

    def can_parse(self, file: FileEntry) -> bool: ...
    def parse(self, file: FileEntry, options: dict) -> ParsedDocument: ...
    # ParsedDocument: title, version, pages/sections, blocks: list[Block], warnings

class Block(Protocol):
    text: str
    section_path: list[str]
    page: int | None
    anchor: dict | None        # {"sheet", "row", "column"} | {"line_start", "line_end"}
    kind: str                  # "text" | "table" | "figure" | "code"
```

Rules: a guaranteed plain-text fallback always exists; parse failures return a `ParsedDocument`
with `warnings` instead of raising where partial content is recoverable; structure is preserved
where the format supports it (FR-003, FR-004).

## Connector

```python
class Connector(Protocol):
    family: str                # e.g. "postgres", "neo4j", "mongodb", "qdrant"

    def test(self, dsn_ref: str) -> bool: ...
    def introspect(self, dsn_ref: str) -> Schema: ...
    def validate(self, query: str) -> ValidatedQuery: ...
    # ValidatedQuery: query, kind ("select"|"explain"|"find"|"cypher_read"), params, limit
    def execute(self, dsn_ref: str, vq: ValidatedQuery, timeout_s: float, row_limit: int) -> ResultSet: ...
    # ResultSet: rows, columns, truncated, elapsed_ms
```

Rules (NFR-004): connections are read-only; `validate` rejects anything that is not a read
statement, rejects multi-statement input, and enforces dialect-specific limits; `execute` runs
with a server-side timeout and row cap; every result returned to the answer engine is wrapped
as `Evidence(kind="database_row", query_text=..., result_ref=...)` (FR-014, FR-015).

## DomainPack

```python
class DomainPack(Protocol):
    name: str
    version: str

    def manifest(self) -> PackManifest: ...
    # PackManifest: compatible_core, parsers, ontology_files, terminology, templates, retention_profile
    def register(self, registry: PackRegistry) -> None: ...
    def unregister(self, registry: PackRegistry) -> None: ...
```

Rules: register/unregister must be symmetric so a pack can be disabled without residual state
(SC-006); no pack may modify core modules; pack tests run against the core suite.

## Provider (LLM / embedding / reranker)

```python
class ChatProvider(Protocol):
    name: str
    def complete(self, messages: list[Message], spec: ProviderSpec) -> Completion: ...

class EmbeddingProvider(Protocol):
    name: str
    def embed(self, texts: list[str]) -> list[list[float]]: ...

class Reranker(Protocol):
    name: str
    def rerank(self, query: str, candidates: list[Evidence]) -> list[Evidence]: ...
```

Rules: local providers are always registered; cloud providers only when the workspace admin
enables them (research.md R10); no provider receives workspace data without an explicit
workspace setting.
