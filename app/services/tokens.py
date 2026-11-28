from __future__ import annotations

import hashlib
import hmac
import secrets
from datetime import timedelta

from flask import current_app
from sqlalchemy import update

from ..extensions import db
from ..models import EnrollmentToken, Student, utcnow


def _hash_token(raw_token: str) -> str:
    configured_key = current_app.config.get("ENROLLMENT_TOKEN_HASH_KEY")
    key = configured_key or current_app.config.get("SECRET_KEY")
    if not key or not raw_token:
        raise ValueError("token and token hash key are required")
    return hmac.new(
        str(key).encode("utf-8"),
        raw_token.encode("utf-8"),
        hashlib.sha256,
    ).hexdigest()


def _student_id(value: str) -> int:
    try:
        parsed = int(str(value))
    except (TypeError, ValueError) as exc:
        raise ValueError("student_id must be an integer") from exc
    if parsed <= 0:
        raise ValueError("student_id must be positive")
    return parsed


def issue_enrollment_token(student_id: str, *, commit: bool = True) -> str:
    target_id = _student_id(student_id)
    student = db.session.get(Student, target_id)
    if not student or student.status != "active":
        raise ValueError("student is unavailable")
    raw_token = secrets.token_urlsafe(48)
    ttl_seconds = int(
        current_app.config.get("ENROLLMENT_TOKEN_TTL_SECONDS", 600)
    )
    db.session.add(
        EnrollmentToken(
            student_id=target_id,
            token_hash=_hash_token(raw_token),
            expires_at=utcnow() + timedelta(seconds=ttl_seconds),
        )
    )
    db.session.flush()
    if commit:
        db.session.commit()
    return raw_token


def active_enrollment_token(raw_token: str) -> EnrollmentToken | None:
    if not raw_token:
        return None
    token = db.session.execute(
        db.select(EnrollmentToken).filter_by(token_hash=_hash_token(raw_token))
    ).scalar_one_or_none()
    if (
        not token
        or token.used_at is not None
        or token.expires_at <= utcnow()
    ):
        return None
    return token


def consume_enrollment_token(
    raw_token: str,
    student_id: str,
    *,
    commit: bool = True,
) -> bool:
    """Atomically consume an unexpired, unused token exactly once."""
    try:
        target_id = _student_id(student_id)
    except ValueError:
        return False
    if not raw_token:
        return False
    now = utcnow()
    consumed = db.session.execute(
        update(EnrollmentToken)
        .where(
            EnrollmentToken.token_hash == _hash_token(raw_token),
            EnrollmentToken.student_id == target_id,
            EnrollmentToken.used_at.is_(None),
            EnrollmentToken.expires_at > now,
        )
        .values(used_at=now)
    )
    if commit:
        db.session.commit()
    return consumed.rowcount == 1
