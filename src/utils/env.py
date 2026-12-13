"""Environment variable helpers shared across modules.

One implementation of the boolean/numeric parsing each subsystem used to
duplicate. Values are read from ``os.environ``; an unset or empty variable
returns the default, and malformed numbers fall back to the default instead
of raising.
"""
from __future__ import annotations

import os

TRUE_VALUES = ("1", "true", "yes", "on")


def env_bool(name: str, default: bool = False) -> bool:
    raw = os.environ.get(name)
    if raw is None or raw.strip() == "":
        return default
    return raw.strip().lower() in TRUE_VALUES


def env_int(name: str, default: int) -> int:
    raw = os.environ.get(name)
    if raw is None or raw.strip() == "":
        return default
    try:
        return int(raw)
    except ValueError:
        return default


def env_float(name: str, default: float) -> float:
    raw = os.environ.get(name)
    if raw is None or raw.strip() == "":
        return default
    try:
        return float(raw)
    except ValueError:
        return default
