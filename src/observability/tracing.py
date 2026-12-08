"""OpenTelemetry tracing (optional) with no-op fallback.

If the OpenTelemetry SDK is not installed, all helpers degrade to no-ops so the
application keeps working in local-only mode.
"""

from __future__ import annotations

import contextlib
import os
import time
from typing import Any, Callable, Optional

from .context import get_request_id

OTEL_AVAILABLE = False
_trace = None
_metrics = None
_otel_tracer_provider = None

try:  # pragma: no cover - optional dependency
    from opentelemetry import trace as _trace_mod
    from opentelemetry import metrics as _metrics_mod
    _trace = _trace_mod
    _metrics = _metrics_mod
    OTEL_AVAILABLE = True
except Exception:  # pragma: no cover
    OTEL_AVAILABLE = False
    _trace = None
    _metrics = None


# ---------- no-op stand-ins ----------

class _NoopSpan:
    def __init__(self, name: str, attributes: Optional[dict] = None):
        self.name = name
        self.attributes = dict(attributes or {})

    def set_attribute(self, key: str, value: Any) -> None:
        self.attributes[key] = value

    def set_attributes(self, attrs: dict) -> None:
        self.attributes.update(attrs or {})

    def add_event(self, name: str, attributes: Optional[dict] = None) -> None:
        pass

    def record_exception(self, exc: BaseException) -> None:
        pass

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False


class _NoopTracer:
    def start_as_current_span(self, name: str, attributes: Optional[dict] = None):
        return _NoopSpan(name, attributes)

    def start_span(self, name: str, attributes: Optional[dict] = None):
        return _NoopSpan(name, attributes)


class _NoopMeter:
    def create_histogram(self, *a, **k):
        return _NoopInstrument()

    def create_counter(self, *a, **k):
        return _NoopInstrument()

    def create_up_down_counter(self, *a, **k):
        return _NoopInstrument()


class _NoopInstrument:
    def record(self, *a, **k):
        pass

    def add(self, *a, **k):
        pass


_tracer_cache: dict[str, Any] = {}
_meter_cache: dict[str, Any] = {}
_instruments: dict[str, Any] = {}
_latency_samples: dict[str, list[float]] = {}
_request_samples: list[dict] = []
_MAX_SAMPLES = 1000


def configure_tracing(service_name: Optional[str] = None,
                      endpoint: Optional[str] = None) -> None:
    """Configure OTel SDK providers when available (env-driven)."""
    global _otel_tracer_provider
    if not OTEL_AVAILABLE:
        return
    service_name = service_name or os.environ.get("OTEL_SERVICE_NAME", "asrbrain")
    endpoint = endpoint or os.environ.get("OTEL_EXPORTER_OTLP_ENDPOINT")
    try:
        from opentelemetry.sdk.resources import Resource
        from opentelemetry.sdk.trace import TracerProvider
        from opentelemetry.sdk.trace.export import BatchSpanProcessor
        resource = Resource.create({"service.name": service_name})
        provider = TracerProvider(resource=resource)
        if endpoint:
            try:
                from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter
                provider.add_span_processor(BatchSpanProcessor(OTLPSpanExporter(endpoint=endpoint)))
            except Exception:
                pass
        _trace.set_tracer_provider(provider)
        _otel_tracer_provider = provider
    except Exception:
        pass
    # metrics
    try:
        from opentelemetry.sdk.metrics import MeterProvider
        from opentelemetry.sdk.metrics.export import PeriodicExportingMetricReader
        if endpoint:
            try:
                from opentelemetry.exporter.otlp.proto.http.metric_exporter import OTLPMetricExporter
                reader = PeriodicExportingMetricReader(OTLPMetricExporter(endpoint=endpoint))
                _metrics.set_meter_provider(MeterProvider(metric_readers=[reader],
                                                          resource=Resource.create({"service.name": service_name})))
            except Exception:
                _metrics.set_meter_provider(MeterProvider(resource=Resource.create({"service.name": service_name})))
        else:
            _metrics.set_meter_provider(MeterProvider(resource=Resource.create({"service.name": service_name})))
    except Exception:
        pass


def get_tracer(name: str = "asrbrain") -> Any:
    if name in _tracer_cache:
        return _tracer_cache[name]
    if OTEL_AVAILABLE:
        try:
            tracer = _trace.get_tracer(name)
        except Exception:
            tracer = _NoopTracer()
    else:
        tracer = _NoopTracer()
    _tracer_cache[name] = tracer
    return tracer


def get_meter(name: str = "asrbrain") -> Any:
    if name in _meter_cache:
        return _meter_cache[name]
    if OTEL_AVAILABLE:
        try:
            meter = _metrics.get_meter(name)
        except Exception:
            meter = _NoopMeter()
    else:
        meter = _NoopMeter()
    _meter_cache[name] = meter
    return meter


def _make_span(name: str, attributes: Optional[dict] = None):
    attrs = {"request.id": get_request_id()}
    if attributes:
        attrs.update(attributes)
    tracer = get_tracer()
    try:
        return tracer.start_as_current_span(name, attributes=attrs)
    except Exception:
        return _NoopSpan(name, attrs)


@contextlib.contextmanager
def span(name: str, attributes: Optional[dict] = None, tracer_name: str = "asrbrain"):
    # tracer_name ignored for cache simplicity; get_tracer default
    ctx = _make_span(name, attributes)
    try:
        yield ctx
    finally:
        pass


# alias
trace_span = span


def _latency_hist(name: str):
    key = f"hist:{name}"
    if key in _instruments:
        return _instruments[key]
    meter = get_meter()
    try:
        inst = meter.create_histogram(name, unit="ms", description=f"Latency for {name}")
    except Exception:
        inst = _NoopInstrument()
    _instruments[key] = inst
    return inst


def _counter(name: str):
    key = f"counter:{name}"
    if key in _instruments:
        return _instruments[key]
    meter = get_meter()
    try:
        inst = meter.create_counter(name, description=name)
    except Exception:
        inst = _NoopInstrument()
    _instruments[key] = inst
    return inst


def record_latency(operation: str, duration_ms: float, request_id: Optional[str] = None,
                   attributes: Optional[dict] = None) -> None:
    rid = request_id if request_id is not None else get_request_id()
    attrs = {"request.id": rid, "operation": operation}
    if attributes:
        attrs.update(attributes)
    try:
        _latency_hist(f"asrbrain.{operation}.duration_ms").record(duration_ms, attrs)
    except Exception:
        pass
    # in-memory fallback
    _latency_samples.setdefault(operation, [])
    if len(_latency_samples[operation]) >= _MAX_SAMPLES:
        _latency_samples[operation].pop(0)
    _latency_samples[operation].append(float(duration_ms))


def record_request(request_id: Optional[str] = None, status_code: int = 200,
                   duration_ms: float = 0.0, method: str = "", path: str = "") -> None:
    rid = request_id if request_id is not None else get_request_id()
    try:
        _counter("asrbrain.requests").add(1, {"request.id": rid, "status_code": status_code,
                                              "method": method, "path": path})
    except Exception:
        pass
    _request_samples.append({
        "request_id": rid, "status_code": status_code, "duration_ms": duration_ms,
        "method": method, "path": path, "ts": time.time(),
    })
    if len(_request_samples) > _MAX_SAMPLES:
        _request_samples.pop(0)
    # update global METRICS for admin endpoint compatibility
    try:
        from .metrics import METRICS
        METRICS["requests"] = METRICS.get("requests", 0) + 1
        METRICS["latency_ms_sum"] = METRICS.get("latency_ms_sum", 0.0) + float(duration_ms)
        if status_code >= 400:
            METRICS["errors"] = METRICS.get("errors", 0) + 1
    except Exception:
        pass


def metrics_snapshot() -> dict:
    out = {
        "latency_samples": {k: (sum(v) / len(v) if v else 0.0, len(v)) for k, v in _latency_samples.items()},
        "requests": len(_request_samples),
    }
    try:
        from .metrics import METRICS
        out["counters"] = dict(METRICS)
    except Exception:
        pass
    return out


def _flexible_trace(name_default: str):
    """Return a callable supporting decorator and context-manager usage."""

    def factory(*args, **kwargs):
        # decorator usage: first positional is a callable
        if args and callable(args[0]) and not kwargs.get("_force_cm"):
            fn = args[0]

            def wrapper(*a, **k):
                attrs = kwargs.get("attributes")
                with span(kwargs.get("name", name_default), attributes=attrs):
                    return fn(*a, **k)

            # preserve metadata
            try:
                wrapper.__name__ = getattr(fn, "__name__", name_default)
                wrapper.__doc__ = fn.__doc__
            except Exception:
                pass
            return wrapper

        # context manager usage
        name = kwargs.pop("name", name_default)
        attrs = kwargs.pop("attributes", None)
        if "attributes" not in kwargs and args and isinstance(args[0], str):
            name = args[0]
            if len(args) > 1 and isinstance(args[1], dict):
                attrs = args[1]
        return span(name, attributes=attrs)

    return factory


trace_retrieval = _flexible_trace("retrieval")
trace_generation = _flexible_trace("generation")