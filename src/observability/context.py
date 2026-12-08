"""Request-id context propagation for logs and traces."""

from __future__ import annotations

import contextvars
import uuid
from contextlib import contextmanager
from typing import Optional

_request_id_var: contextvars.ContextVar[str] = contextvars.ContextVar(
    "asrbrain_request_id", default=""
)


def get_request_id() -> str:
    rid = _request_id_var.get()
    if not rid:
        rid = ""
    return rid


def current_request_id() -> str:
    return get_request_id()


def set_request_id(request_id: Optional[str] = None) -> str:
    rid = request_id or str(uuid.uuid4())
    _request_id_var.set(rid)
    return rid


def reset_request_id(token) -> None:
    try:
        _request_id_var.reset(token)
    except Exception:
        pass


@contextmanager
def request_context(request_id: Optional[str] = None):
    rid = request_id or get_request_id() or str(uuid.uuid4())
    token = _request_id_var.set(rid)
    try:
        yield rid
    finally:
        try:
            _request_id_var.reset(token)
        except Exception:
            pass


def bind_request_id(request_id: Optional[str] = None) -> str:
    return set_request_id(request_id)