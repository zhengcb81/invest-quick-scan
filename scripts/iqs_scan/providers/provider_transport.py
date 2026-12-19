"""Small JSON HTTP transport shared by model and search adapters."""
from __future__ import annotations

import json
import re
import urllib.error
import urllib.request
from contextlib import contextmanager
from contextvars import ContextVar
from hashlib import sha256
from http.client import HTTPException, IncompleteRead
from time import monotonic

from ..foundation.api import record_operation_failure
from .model_config import classify_failover_error

API_PROTOCOL = "iqs.provider-json-transport-api/1.0.0"
PUBLIC_API_EXPORTS = frozenset({
    "API_PROTOCOL", "PUBLIC_API_EXPORTS", "post_json", "provider_question_scope",
})
_QUESTION: ContextVar[str | None] = ContextVar("iqs_provider_question", default=None)
_READ_CHUNK_BYTES = 64 * 1024
_MAX_ERROR_BODY_BYTES = 4096
_MAX_ERROR_SNIPPET_CHARS = 240
_SECRET_PATTERNS = (
    re.compile(r"(?i)(Bearer\s+)[A-Za-z0-9._~+/=-]{6,}"),
    re.compile(r"(?i)(Basic\s+)[A-Za-z0-9._~+/=-]{6,}"),
    re.compile(r"(?i)\b(sk|pk|ak|rk)-[A-Za-z0-9_-]{8,}\b"),
    re.compile(r"(?i)([?&](?:api_?key|access_?token|token|secret|password|auth|signature|private)=)[^&\s\"']+"),
    re.compile(r'(?i)("(?:api_?key|access_?token|token|secret|password|authorization)"\s*:\s*")[^"]+(")'),
)


@contextmanager
def provider_question_scope(question_id: str):
    """Group same-question retries by a native identifier, without storing its text."""
    reference = "question-" + sha256(str(question_id).encode("utf-8")).hexdigest()
    token = _QUESTION.set(reference)
    try:
        yield
    finally:
        _QUESTION.reset(token)


def _sanitize_error_text(text: str, *, secrets_to_strip: tuple[str, ...] = ()) -> str:
    cleaned = text
    for secret in secrets_to_strip:
        if isinstance(secret, str) and len(secret) >= 4:
            cleaned = cleaned.replace(secret, "[REDACTED]")
    cleaned = _SECRET_PATTERNS[0].sub(r"\1[REDACTED]", cleaned)
    cleaned = _SECRET_PATTERNS[1].sub(r"\1[REDACTED]", cleaned)
    cleaned = _SECRET_PATTERNS[2].sub("[REDACTED]", cleaned)
    cleaned = _SECRET_PATTERNS[3].sub(r"\1[REDACTED]", cleaned)
    cleaned = _SECRET_PATTERNS[4].sub(r"\1[REDACTED]\2", cleaned)
    cleaned = re.sub(r"\s+", " ", cleaned).strip()
    if len(cleaned) > _MAX_ERROR_SNIPPET_CHARS:
        cleaned = cleaned[: _MAX_ERROR_SNIPPET_CHARS - 3].rstrip() + "..."
    return cleaned


def _extract_http_error_detail(
    error: urllib.error.HTTPError,
    *,
    secrets_to_strip: tuple[str, ...] = (),
) -> dict:
    """Read a bounded, secret-stripped diagnostic summary from an HTTP error body."""
    raw_bytes = b""
    try:
        raw_bytes = error.read(_MAX_ERROR_BODY_BYTES) or b""
    except Exception:
        raw_bytes = b""
    finally:
        try:
            error.close()
        except OSError:
            pass

    provider_code: str | None = None
    snippet = ""
    if raw_bytes:
        decoded = raw_bytes.decode("utf-8", errors="replace").strip()
        try:
            parsed = json.loads(decoded)
        except ValueError:
            parsed = None
        if isinstance(parsed, dict):
            err_obj = parsed.get("error")
            if isinstance(err_obj, dict):
                raw_code = err_obj.get("code") or err_obj.get("type")
                raw_msg = err_obj.get("message") or err_obj.get("detail") or ""
                if raw_code is not None:
                    provider_code = _sanitize_error_text(str(raw_code), secrets_to_strip=secrets_to_strip)[:80] or None
                snippet = _sanitize_error_text(str(raw_msg), secrets_to_strip=secrets_to_strip)
            elif isinstance(err_obj, str):
                snippet = _sanitize_error_text(err_obj, secrets_to_strip=secrets_to_strip)
            else:
                raw_code = parsed.get("code") or parsed.get("type")
                raw_msg = parsed.get("message") or parsed.get("detail") or decoded
                if raw_code is not None:
                    provider_code = _sanitize_error_text(str(raw_code), secrets_to_strip=secrets_to_strip)[:80] or None
                snippet = _sanitize_error_text(str(raw_msg), secrets_to_strip=secrets_to_strip)
        else:
            snippet = _sanitize_error_text(decoded, secrets_to_strip=secrets_to_strip)

    if snippet in {"[REDACTED]", ""}:
        snippet = ""
    if provider_code == "[REDACTED]":
        provider_code = None

    classification = classify_failover_error(
        error.code,
        error_code=provider_code,
        body_snippet=snippet,
    )
    extra: dict = {"http_error_class": classification["category"]}
    if provider_code:
        extra["provider_error_code"] = provider_code
    if snippet:
        extra["error_snippet"] = snippet
    return extra


def _failure(
    error: BaseException,
    code: str,
    marker: str,
    *,
    status: int = 0,
    extra: dict | None = None,
) -> tuple[int, dict]:
    # Each question owns its occurrence. The issue still groups common causes.
    stage = "provider.http/" + code.removeprefix("provider_")
    record_operation_failure(
        error,
        stage,
        code=code,
        substep=_QUESTION.get(),
        include_message=False,
    )
    payload = {"error": marker}
    if extra:
        payload.update(extra)
    return status, payload


def _response_payload(response, deadline):
    data = bytearray()
    while True:
        if deadline is not None and monotonic() >= deadline:
            raise TimeoutError("provider response deadline reached")
        part = response.read1(_READ_CHUNK_BYTES)
        if not part:
            break
        data.extend(part)
    remaining = getattr(response, "length", None)
    if type(remaining) is int and remaining > 0:
        raise IncompleteRead(bytes(data), remaining)
    return json.loads(data.decode("utf-8"))


def post_json(url: str, key: str, body: dict, timeout: float) -> tuple[int, dict]:
    """POST JSON and return a status/payload pair for every transport outcome."""
    data = json.dumps(body, ensure_ascii=False).encode("utf-8")
    deadline = monotonic() + timeout if timeout is not None else None
    try:
        request = urllib.request.Request(url, data=data, method="POST", headers={
            "Authorization": "Bearer " + key,
            "Content-Type": "application/json",
        })
        with urllib.request.urlopen(request, timeout=timeout) as response:
            return response.status, _response_payload(response, deadline)
    except urllib.error.HTTPError as error:
        extra = _extract_http_error_detail(error, secrets_to_strip=(key,) if key else ())
        return _failure(
            error,
            f"provider_http_{error.code}",
            "http_error",
            status=error.code,
            extra=extra,
        )
    except TimeoutError as error:
        return _failure(error, "provider_transport_timeout", "timeout")
    except urllib.error.URLError as error:
        reason = error.reason
        if isinstance(reason, TimeoutError):
            return _failure(reason, "provider_transport_timeout", "timeout")
        cause = reason if isinstance(reason, BaseException) else error
        return _failure(cause, "provider_transport_error", "transport")
    except (json.JSONDecodeError, UnicodeDecodeError) as error:
        return _failure(error, "provider_invalid_response", "transport")
    except (OSError, ValueError, HTTPException) as error:
        return _failure(error, "provider_transport_error", "transport")
