"""Observability helpers for AsrBrain: tracing, metrics, structured logging."""

from .context import (  # noqa: F401
    get_request_id,
    set_request_id,
    reset_request_id,
    request_context,
    current_request_id,
)
from .logging import (  # noqa: F401
    get_logger,
    configure_logging,
    log_stage,
    StructuredLogger,
    RequestIDFilter,
    JsonFormatter,
)
from .tracing import (  # noqa: F401
    OTEL_AVAILABLE,
    get_tracer,
    get_meter,
    span,
    trace_span,
    trace_retrieval,
    trace_generation,
    record_latency,
    record_request,
    metrics_snapshot,
    configure_tracing,
)
from .metrics import (  # noqa: F401
    MetricsRecorder,
    METRICS,
    record_latency as record_latency_metric,
)

__all__ = [
    "get_request_id", "set_request_id", "reset_request_id", "request_context",
    "current_request_id", "get_logger", "configure_logging", "log_stage",
    "StructuredLogger", "RequestIDFilter", "JsonFormatter", "OTEL_AVAILABLE",
    "get_tracer", "get_meter", "span", "trace_span", "trace_retrieval",
    "trace_generation", "record_latency", "record_request", "metrics_snapshot",
    "configure_tracing", "MetricsRecorder", "METRICS",
]