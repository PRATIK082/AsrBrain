"""Latency/request metrics helpers (in-memory + OpenTelemetry when available)."""

from __future__ import annotations

from typing import Any, Optional

METRICS: dict[str, Any] = {"requests": 0, "errors": 0, "latency_ms_sum": 0.0}


class MetricsRecorder:
    def __init__(self):
        self.data = METRICS

    def incr_requests(self) -> None:
        self.data["requests"] = self.data.get("requests", 0) + 1

    def incr_errors(self) -> None:
        self.data["errors"] = self.data.get("errors", 0) + 1

    def record_latency(self, duration_ms: float) -> None:
        self.data["latency_ms_sum"] = self.data.get("latency_ms_sum", 0.0) + float(duration_ms)

    def snapshot(self) -> dict:
        reqs = self.data.get("requests") or 1
        return {
            "requests": int(self.data.get("requests", 0)),
            "errors": int(self.data.get("errors", 0)),
            "avg_latency_ms": round(self.data.get("latency_ms_sum", 0.0) / reqs, 1),
        }


def record_latency(operation: str, duration_ms: float, **kwargs: Any) -> None:
    from .tracing import record_latency as _rl
    _rl(operation, duration_ms, **kwargs)


# keep module-level METRICS in sync with api._METRICS lazily via helper
def sync_metrics(target: dict) -> None:
    for k in ("requests", "errors", "latency_ms_sum"):
        if k in target:
            METRICS[k] = target[k]