from __future__ import annotations

import json
import re
import uuid
from datetime import date, datetime
from typing import Any

from flask import g, has_request_context

from .extensions import db
from .models import AuditLog
from .services.time import utc_isoformat


REDACTED = "[REDACTED]"

_SENSITIVE_KEYS = {
    "access_token",
    "api_key",
    "authorization",
    "base64",
    "biometric",
    "biometrics",
    "ciphertext",
    "cookie",
    "cookies",
    "credential",
    "credentials",
    "embedding",
    "embeddings",
    "encrypted_blob",
    "face_image",
    "feature_vector",
    "image",
    "image_base64",
    "image_bytes",
    "nonce",
    "password",
    "password_hash",
    "passwd",
    "private_key",
    "raw_image",
    "refresh_token",
    "secret",
    "tag",
    "template_blob",
    "token",
}
_SENSITIVE_KEY_PARTS = (
    "authorization",
    "cookie",
    "credential",
    "embedding",
    "feature_vector",
    "image",
    "password",
    "private_key",
    "secret",
)
_BASE64_VALUE = re.compile(r"^[A-Za-z0-9+/]+={0,2}$")
_SAFE_REQUEST_ID = re.compile(r"^[A-Za-z0-9._-]{1,64}$")


def _normalized_key(key: Any) -> str:
    value = re.sub(r"([a-z0-9])([A-Z])", r"\1_\2", str(key))
    return re.sub(r"[^a-z0-9]+", "_", value.lower()).strip("_")


def _is_sensitive_key(key: Any) -> bool:
    normalized = _normalized_key(key)
    if normalized in _SENSITIVE_KEYS:
        return True
    if normalized.endswith("_token") or normalized.endswith("_secret"):
        return True
    return any(part in normalized for part in _SENSITIVE_KEY_PARTS)


def _looks_like_base64(value: str) -> bool:
    compact = value.strip()
    return (
        len(compact) >= 64
        and len(compact) % 4 == 0
        and bool(_BASE64_VALUE.fullmatch(compact))
    )


def _redact_value(value: Any) -> Any:
    if isinstance(value, (bytes, bytearray, memoryview)):
        return REDACTED
    if isinstance(value, datetime):
        return utc_isoformat(value)
    if isinstance(value, date):
        return value.isoformat()
    if isinstance(value, str):
        stripped = value.strip()
        if stripped.startswith("data:") and ";base64," in stripped:
            return REDACTED
        if stripped.count(".") == 2 and stripped.startswith("eyJ"):
            return REDACTED
        if _looks_like_base64(stripped):
            return REDACTED
        if stripped.startswith(("{", "[")):
            try:
                parsed = json.loads(stripped)
            except (TypeError, ValueError):
                return value
            return redact_sensitive(parsed)
        return value
    if isinstance(value, dict):
        return redact_sensitive(value)
    if isinstance(value, (list, tuple, set)):
        items = list(value)
        if len(items) == 128 and all(
            isinstance(item, (int, float)) and not isinstance(item, bool)
            for item in items
        ):
            return REDACTED
        return [_redact_value(item) for item in items]
    return value


def redact_sensitive(value: Any) -> Any:
    """Recursively remove biometric, credential, and raw-image material."""
    if isinstance(value, dict):
        return {
            str(key): (
                REDACTED if _is_sensitive_key(key) else _redact_value(item)
            )
            for key, item in value.items()
        }
    return _redact_value(value)


def safe_audit_detail(raw_detail: str | None) -> Any:
    if not raw_detail:
        return None
    try:
        decoded = json.loads(raw_detail)
    except (TypeError, ValueError):
        return _redact_value(raw_detail)
    return redact_sensitive(decoded)


def _request_id() -> str | None:
    if not has_request_context():
        return None
    return getattr(g, "request_id", None)


def write_audit(
    event_type: str,
    actor_id: str,
    resource_type: str,
    resource_id: str,
    result: str,
    request_id: str | None,
    detail: Any = None,
    *,
    actor_type: str | None = None,
) -> AuditLog:
    """Add a redacted audit record to the current transaction."""
    actor_value = str(actor_id)
    inferred_actor_type = "system"
    if actor_type:
        inferred_actor_type = str(actor_type)
    elif ":" in actor_value:
        inferred_actor_type = actor_value.split(":", 1)[0] or "system"

    safe_detail = redact_sensitive(detail)
    effective_request_id = request_id if request_id is not None else _request_id()
    if (
        not effective_request_id
        or not _SAFE_REQUEST_ID.fullmatch(str(effective_request_id))
    ):
        effective_request_id = f"internal-{uuid.uuid4().hex}"

    audit = AuditLog(
        event_type=str(event_type)[:80],
        actor_type=inferred_actor_type[:32],
        actor_id=actor_value[:80],
        resource_type=str(resource_type)[:80],
        resource_id=str(resource_id)[:80],
        result=str(result)[:40],
        request_id=str(effective_request_id),
        detail_json=(
            json.dumps(
                safe_detail,
                ensure_ascii=False,
                separators=(",", ":"),
            )
            if safe_detail is not None
            else None
        ),
    )
    db.session.add(audit)
    db.session.flush()
    return audit
