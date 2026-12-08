"""LLM provider abstraction (req. 4): local Ollama + any OpenAI-compatible cloud
(OpenAI GPT, Gemini OpenAI-compat endpoint, Opencode/Cloud, OpenRouter, self-hosted).

API keys are passed per-request from UI session state — never logged, never persisted.
Supports streaming (SSE-style token events) and non-streaming drafts.
"""
from __future__ import annotations
from dataclasses import dataclass
from typing import Iterator
from urllib.parse import urlparse
import httpx

LOCAL_HOSTS = {"localhost", "127.0.0.1", "::1", "0.0.0.0"}


@dataclass
class ProviderSpec:
    kind: str = "ollama"          # ollama | openai_compat
    model: str = ""
    base_url: str = "http://127.0.0.1:11434"
    api_key: str = ""             # session-only
    timeout_s: float = 120.0


def list_ollama_models(base_url: str = "http://127.0.0.1:11434") -> list[str]:
    try:
        r = httpx.get(f"{base_url}/api/tags", timeout=5.0)
        return [m.get("name", "") for m in r.json().get("models", [])]
    except Exception:
        return []


def is_local_provider(spec: ProviderSpec) -> bool:
    kind = getattr(spec, "kind", "") or ""
    if kind == "ollama":
        return True
    try:
        host = (urlparse(getattr(spec, "base_url", "") or "").hostname or "").lower()
    except Exception:
        host = ""
    if host in LOCAL_HOSTS:
        return True
    if host.endswith(".local") or host.endswith(".localhost"):
        return True
    return False


def _security_context_from(kwargs: dict):
    for key in ("ctx", "security_context", "context", "security_ctx", "securityContext"):
        val = kwargs.get(key)
        if val is not None:
            return val
    return None


def enforce_local_provider(spec: ProviderSpec, ctx=None, **kwargs) -> None:
    if ctx is None:
        ctx = _security_context_from(kwargs)
    from ..config.settings import settings as _settings
    try:
        strict = bool(getattr(_settings, "strict_local_only", True))
    except Exception:
        strict = True
    cloud_policy = getattr(ctx, "cloud_policy", None) if ctx is not None else None
    allowed = getattr(ctx, "allowed_model_providers", None) if ctx is not None else None
    kind = getattr(spec, "kind", "") or ""
    if allowed is not None and kind not in (allowed or []):
        raise PermissionError(f"provider kind '{kind}' not allowed by security context")
    local = is_local_provider(spec)
    if (strict or cloud_policy == "local_only") and not local:
        raise PermissionError("local-only policy blocks non-local provider")


def complete(prompt: str, spec: ProviderSpec, ctx=None, **kwargs) -> tuple[str, str]:
    """Returns (draft, note). Falls back to '' on any error (caller uses extractive fallback)."""
    if ctx is None:
        ctx = _security_context_from(kwargs)
    try:
        enforce_local_provider(spec, ctx=ctx)
    except Exception as e:
        return "", str(e)
    from ..config.settings import settings as _s
    num_predict = _s.llm_num_predict
    try:
        if spec.kind == "ollama":
            r = httpx.post(f"{spec.base_url}/api/generate",
                           json={"model": spec.model, "prompt": prompt, "stream": False,
                                 "options": {"temperature": 0.2, "num_ctx": 8192, "top_p": 0.9,
                                             "num_predict": num_predict}},
                           timeout=spec.timeout_s)
            if r.status_code == 200:
                return r.json().get("response", ""), ""
            return "", f"ollama HTTP {r.status_code}"
        # OpenAI-compatible: POST {base}/chat/completions {model, messages}
        headers = {"Authorization": f"Bearer {spec.api_key}"} if spec.api_key else {}
        r = httpx.post(f"{spec.base_url.rstrip('/')}/chat/completions",
                       json={"model": spec.model,
                             "messages": [{"role": "system", "content": "You are an AUTOSAR specification assistant. Answer only from provided evidence with [E#] citations."},
                                          {"role": "user", "content": prompt}],
                             "temperature": 0.2, "max_tokens": num_predict},
                       headers=headers, timeout=spec.timeout_s)
        if r.status_code == 200:
            return r.json()["choices"][0]["message"]["content"], ""
        return "", f"cloud HTTP {r.status_code}: {r.text[:200]}"
    except Exception as e:
        return "", str(e)[:200]


def stream(prompt: str, spec: ProviderSpec, ctx=None, **kwargs) -> Iterator[str]:
    """Yield token strings. Ollama: stream:true NDJSON; OpenAI-compat: SSE data: lines."""
    if ctx is None:
        ctx = _security_context_from(kwargs)
    enforce_local_provider(spec, ctx=ctx)
    from ..config.settings import settings as _s
    num_predict = _s.llm_num_predict
    try:
        if spec.kind == "ollama":
            with httpx.stream("POST", f"{spec.base_url}/api/generate",
                              json={"model": spec.model, "prompt": prompt, "stream": True,
                                    "options": {"temperature": 0.2, "num_ctx": 8192,
                                                "num_predict": num_predict}},
                              timeout=spec.timeout_s) as r:
                for line in r.iter_lines():
                    if not line:
                        continue
                    try:
                        import json as _j
                        d = _j.loads(line)
                        t = d.get("response", "")
                        if t:
                            yield t
                        if d.get("done"):
                            break
                    except Exception:
                        continue
        else:
            headers = {"Authorization": f"Bearer {spec.api_key}"} if spec.api_key else {}
            with httpx.stream("POST", f"{spec.base_url.rstrip('/')}/chat/completions",
                              json={"model": spec.model,
                                    "messages": [{"role": "user", "content": prompt}],
                                    "temperature": 0.2, "stream": True},
                              headers=headers, timeout=spec.timeout_s) as r:
                for line in r.iter_lines():
                    if not line or not line.startswith("data:"):
                        continue
                    payload = line[5:].strip()
                    if payload == "[DONE]":
                        break
                    try:
                        import json as _j
                        d = _j.loads(payload)
                        t = d["choices"][0]["delta"].get("content", "")
                        if t:
                            yield t
                    except Exception:
                        continue
    except Exception:
        return
