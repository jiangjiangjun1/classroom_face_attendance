from __future__ import annotations

import importlib.util
from pathlib import Path

from sqlalchemy.exc import SQLAlchemyError

from ..extensions import db
from ..models import utcnow
from .time import utc_isoformat


def _database_check() -> dict[str, str]:
    try:
        db.session.execute(db.text("SELECT 1"))
        return {"status": "ok"}
    except SQLAlchemyError:
        db.session.rollback()
        return {"status": "unavailable"}


def _model_check(config) -> dict:
    engine = str(config.get("FACE_ENGINE", "mobilenet")).lower()
    if engine == "mock":
        allowed = bool(
            config.get("TESTING")
            or config.get("DEBUG")
            or config.get("FACE_ALLOW_MOCK")
        )
        return {
            "engine": "mock",
            "configured": allowed,
            "status": "ok" if allowed else "restricted",
            "runtime_available": True,
            "weights": "not_required",
        }

    if engine == "mobilenet":
        weights_value = config.get("FACE_MODEL_WEIGHTS")
        weights_configured = bool(
            weights_value and Path(str(weights_value)).is_file()
        )
        runtime_available = (
            importlib.util.find_spec("torch") is not None
            and importlib.util.find_spec("torchvision") is not None
        )
        configured = weights_configured and runtime_available
        return {
            "engine": "mobilenet",
            "configured": configured,
            "status": "configured" if configured else "unconfigured",
            "runtime_available": runtime_available,
            "weights": "configured" if weights_configured else "unconfigured",
        }

    return {
        "engine": "unknown",
        "configured": False,
        "status": "unconfigured",
        "runtime_available": False,
        "weights": "unconfigured",
    }


def health_snapshot(config) -> dict:
    database = _database_check()
    model = _model_check(config)
    database_ready = database["status"] == "ok"
    model_ready = model["status"] in {"ok", "configured"}
    if not database_ready:
        status = "unavailable"
    elif model_ready:
        status = "healthy"
    else:
        status = "degraded"
    return {
        "status": status,
        "checked_at": utc_isoformat(utcnow()),
        "checks": {
            "database": database,
            "face_model": model,
        },
    }
