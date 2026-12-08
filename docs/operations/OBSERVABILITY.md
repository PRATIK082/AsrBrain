# Observability

AsrBrain exposes OpenTelemetry-compatible traces, structured logs with request IDs,
and in-memory latency metrics for retrieval and generation.

## Request IDs

- Every HTTP request gets an `X-Request-ID` (honours an incoming `x-request-id` header,
  otherwise generates a UUID).
- The ID is propagated through:
  - response header `X-Request-ID`
  - structured log records (`request_id` field)
  - trace span attributes (`request.id`)
- Set it manually in tests or scripts via
  `src.observability.context.set_request_id(...)`.

## Structured logging

- Configure with `src.observability.logging.configure_logging()` (JSON by default).
- Log level via `ASRBRAIN_LOG_LEVEL` (default `INFO`).
- Each record is a single JSON object including `ts`, `level`, `logger`, `message`,
  and `request_id`.
- Retrieval/generation stages are logged via `log_stage(...)`.

## OpenTelemetry tracing

OpenTelemetry is an **optional** dependency. When the SDK is not installed, all helpers
degrade to no-ops so local-only deployments keep working.

### Install (optional)

```bash
pip install opentelemetry-api opentelemetry-sdk \
            opentelemetry-exporter-otlp-proto-http
```

### Configure

Environment variables:

- `OTEL_SERVICE_NAME` (default `asrbrain`)
- `OTEL_EXPORTER_OTLP_ENDPOINT` (e.g. `http://localhost:4318`)
- `ASRBRAIN_LOG_LEVEL` (default `INFO`)

Tracing is initialised at API startup via `configure_tracing()`. To run a local collector:

```bash
# Jaeger all-in-one (UI on :16686, OTLP on :4318)
docker run -d --name jaeger \
  -p 16686:16686 -p 4318:4318 \
  jaegertracing/all-in-one:latest
```

Then start the API with `OTEL_EXPORTER_OTLP_ENDPOINT=http://localhost:4318` and open
`http://localhost:16686` to inspect traces. Spans are emitted for:

- `http.request`
- `retrieval`
- `generation`

### Local verification without a collector

If `OTEL_EXPORTER_OTLP_ENDPOINT` is unset, spans are still created in-process (no export)
and latency samples are retained in memory. `GET /api/admin/metrics` returns request
counts, errors, and average latency.

## Metrics

- `GET /api/admin/metrics` (authenticated) returns request count, error count, and
  average latency.
- In-memory latency samples are kept per operation (`retrieval`, `generation`,
  `http_request`) and exposed via `src.observability.tracing.metrics_snapshot()`.

## Files

- `src/observability/context.py` — request-id contextvar
- `src/observability/logging.py` — structured logging + `log_stage`
- `src/observability/tracing.py` — OTel tracing + latency recording
- `src/observability/metrics.py` — counters / snapshots