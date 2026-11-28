from __future__ import annotations

import importlib.util
from pathlib import Path

from sqlalchemy import inspect
from sqlalchemy.exc import SQLAlchemyError

from ..extensions import db
from ..models import utcnow
from .time import utc_isoformat


def _database_check() -> dict:
    try:
        db.session.execute(db.text("SELECT 1"))
        inspector = inspect(db.engine)
        existing_tables = set(inspector.get_table_names())
        required_tables = {
            table.name: {column.name for column in table.columns}
            for table in db.metadata.sorted_tables
        }
        missing_tables = sorted(set(required_tables) - existing_tables)
        missing_columns = 0
        for table_name, required_columns in required_tables.items():
            if table_name not in existing_tables:
                continue
            existing_columns = {
                column["name"]
                for column in inspector.get_columns(table_name)
            }
            missing_columns += len(required_columns - existing_columns)
        schema_ready = not missing_tables and missing_columns == 0
        return {
            "status": "ok" if schema_ready else "unavailable",
            "schema": {
                "status": "ok" if schema_ready else "unavailable",
                "missing_table_count": len(missing_tables),
                "missing_column_count": missing_columns,
            },
        }
    except SQLAlchemyError:
        db.session.rollback()
        return {
            "status": "unavailable",
            "schema": {
                "status": "unavailable",
                "missing_table_count": None,
                "missing_column_count": None,
            },
        }


def _model_check(config) -> dict:
    engine = str(config.get("FACE_ENGINE", "mobilenet")).lower()
    configured_instance = config.get("FACE_ENGINE_INSTANCE")
    if configured_instance is not None:
        try:
            warmup = getattr(configured_instance, "warmup", None)
            if callable(warmup):
                warmup()
        except Exception:
            return {
                "engine": engine,
                "configured": False,
                "status": "unconfigured",
                "runtime_available": True,
                "weights": "unavailable",
            }
        return {
            "engine": engine,
            "configured": True,
            "status": "ok",
            "runtime_available": True,
            "weights": "provided",
        }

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
        if configured:
            try:
                from .face import create_face_engine

                model_engine = create_face_engine(config)
                model_engine.warmup()
            except Exception:
                configured = False
        return {
            "engine": "mobilenet",
            "configured": configured,
            "status": "configured" if configured else "unconfigured",
            "runtime_available": runtime_available,
            "weights": (
                "configured"
                if weights_configured and configured
                else "unavailable"
                if weights_configured
                else "unconfigured"
            ),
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
