"""Structured logging with request IDs.

Follows the existing pattern of ``logging.getLogger(__name__)`` but adds a
JSON formatter and request-id injection via ``src.observability.context``.
"""

from __future__ import annotations

import json
import logging
import os
import time
from typing import Any, Optional

from .context import get_request_id


class JsonFormatter(logging.Formatter):
    """Emit one JSON object per log record, including the current request id."""

    def format(self, record: logging.LogRecord) -> str:
        payload: dict[str, Any] = {
            "ts": time.strftime("%Y-%m-%dT%H:%M:%S", time.localtime(record.created))
            + f".{int(record.msecs):03d}Z",
            "level": record.levelname,
            "logger": record.name,
            "message": record.getMessage(),
            "request_id": getattr(record, "request_id", None) or get_request_id(),
        }
        # standard extras
        for key in ("stage", "duration_ms", "status_code", "method", "path",
                    "candidates", "latency_ms"):
            if hasattr(record, key):
                payload[key] = getattr(record, key)
        # arbitrary extras passed via extra={}
        for k, v in getattr(record, "__dict__", {}).items():
            if k.startswith("_") or k in _STANDARD_ATTRS:
                continue
            if k not in payload and k not in _STANDARD_ATTRS:
                try:
                    json.dumps(v)
                    payload[k] = v
                except (TypeError, ValueError):
                    payload[k] = repr(v)
        if record.exc_info:
            payload["exception"] = self.formatException(record.exc_info)
        return json.dumps(payload, default=str)


_STANDARD_ATTRS = {
    "name", "msg", "args", "levelname", "levelno", "pathname", "filename",
    "module", "exc_info", "exc_text", "stack_info", "lineno", "funcName",
    "created", "msecs", "relativeCreated", "thread", "threadName",
    "processName", "process", "message", "request_id", "stage", "taskName",
    "asctime", "exc_info",
}


class RequestIDFilter(logging.Filter):
    """Inject the current request id into every log record."""

    def filter(self, record: logging.LogRecord) -> bool:
        if not getattr(record, "request_id", None):
            record.request_id = get_request_id()
        return True


def configure_logging(level: Optional[str] = None, json_output: bool = True,
                     force: bool = False) -> None:
    """Configure the root logger. Idempotent unless ``force=True``."""
    root = logging.getLogger()
    if root.handlers and not force:
        # still attach filter to existing handlers
        for h in root.handlers:
            if not any(isinstance(f, RequestIDFilter) for f in h.filters):
                h.addFilter(RequestIDFilter())
        return
    if force:
        for h in list(root.handlers):
            root.removeHandler(h)
    handler = logging.StreamHandler()
    if json_output:
        handler.setFormatter(JsonFormatter())
    else:
        handler.setFormatter(logging.Formatter(
            "%(asctime)s %(levelname)s %(name)s [rid=%(request_id)s] %(message)s"))
    handler.addFilter(RequestIDFilter())
    root.addHandler(handler)
    lvl = level or os.environ.get("ASRBRAIN_LOG_LEVEL", "INFO")
    root.setLevel(getattr(logging, str(lvl).upper(), logging.INFO))


def get_logger(name: str) -> logging.Logger:
    logger = logging.getLogger(name)
    # ensure request-id filter on handlers is not required; filter on logger
    if not any(isinstance(f, RequestIDFilter) for f in logger.filters):
        logger.addFilter(RequestIDFilter())
    return logger


class StructuredLogger:
    """Thin wrapper that merges a base context into every log call."""

    def __init__(self, name: str, **context: Any):
        self._logger = get_logger(name)
        self._context = dict(context)

    def _log(self, level: int, event: str, **fields: Any) -> None:
        extra = {"request_id": get_request_id(), **self._context, **fields}
        self._logger.log(level, event, extra=extra)

    def debug(self, event: str, **fields: Any) -> None:
        self._log(logging.DEBUG, event, **fields)

    def info(self, event: str, **fields: Any) -> None:
        self._log(logging.INFO, event, **fields)

    def warning(self, event: str, **fields: Any) -> None:
        self._log(logging.WARNING, event, **fields)

    def error(self, event: str, **fields: Any) -> None:
        self._log(logging.ERROR, event, **fields)


def log_stage(logger: Any, stage: str, request_id: Optional[str] = None, **fields: Any) -> None:
    """Log a retrieval/generation stage in a structured way.

    ``logger`` may be a logger instance or a logger name string.
    """
    if isinstance(logger, str):
        logger = get_logger(logger)
    rid = request_id if request_id is not None else get_request_id()
    extra = {"stage": stage, "request_id": rid, **fields}
    try:
        logger.info("stage=%s", stage, extra=extra)
    except Exception:
        try:
            logger.info("stage=%s rid=%s %s", stage, rid, fields)
        except Exception:
            pass