from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

from app import create_app
from app.extensions import db
from app.models import Teacher


def _config(database_path, **overrides):
    config = {
        "TESTING": True,
        "SECRET_KEY": "deployment-test-secret",
        "SQLALCHEMY_DATABASE_URI": f"sqlite:///{database_path}",
        "AUTO_CREATE_DB": False,
        "TEACHER_USERNAME": "deployment-teacher",
        "TEACHER_PASSWORD": "test-password-123",
        "TEACHER_MUST_CHANGE_PASSWORD": False,
        "SESSION_COOKIE_SECURE": False,
        "FACE_ENGINE": "mock",
        "FACE_ALLOW_MOCK": True,
        "FACE_MODEL_VERSION": "mock-v1",
    }
    config.update(overrides)
    return config


def test_empty_database_is_unavailable(tmp_path):
    app = create_app(_config(tmp_path / "empty.db"))

    response = app.test_client().get("/api/v1/health")

    assert response.status_code == 503
    body = response.get_json()
    assert body["code"] == 50001
    assert body["data"]["status"] == "unavailable"
    assert body["data"]["checks"]["database"]["status"] == "unavailable"
    assert body["data"]["checks"]["database"]["schema"]["status"] == "unavailable"


def test_health_rejects_missing_current_schema_column(tmp_path):
    app = create_app(_config(tmp_path / "incomplete.db"))
    with app.app_context():
        db.create_all()
        db.session.execute(
            db.text("ALTER TABLE class_student DROP COLUMN inactive_at")
        )
        db.session.commit()

    response = app.test_client().get("/api/v1/health")

    assert response.status_code == 503
    body = response.get_json()
    assert body["data"]["status"] == "unavailable"
    schema = body["data"]["checks"]["database"]["schema"]
    assert schema["status"] == "unavailable"
    assert schema["missing_column_count"] >= 1


def test_documented_bootstrap_creates_schema_teacher_and_login(tmp_path):
    database_path = tmp_path / "bootstrapped.db"
    env = os.environ.copy()
    env.update(
        {
            "APP_ENV": "test",
            "SECRET_KEY": "bootstrap-test-secret",
            "DATABASE_URL": f"sqlite:///{database_path}",
            "AUTO_CREATE_DB": "false",
            "TEACHER_USERNAME": "bootstrap-teacher",
            "TEACHER_PASSWORD": "test-password-123",
            "TEACHER_MUST_CHANGE_PASSWORD": "false",
            "FACE_ENGINE": "mock",
            "FACE_ALLOW_MOCK": "true",
            "FACE_MODEL_VERSION": "mock-v1",
            "SESSION_COOKIE_SECURE": "false",
        }
    )
    command = [sys.executable, "-m", "scripts.bootstrap"]
    project_root = Path(__file__).resolve().parents[1]

    first = subprocess.run(
        command,
        cwd=project_root,
        env=env,
        check=False,
        capture_output=True,
        text=True,
    )
    second = subprocess.run(
        command,
        cwd=project_root,
        env=env,
        check=False,
        capture_output=True,
        text=True,
    )

    assert first.returncode == 0, first.stderr
    assert second.returncode == 0, second.stderr
    app = create_app(_config(database_path))
    with app.app_context():
        assert len(db.session.execute(db.select(Teacher)).scalars().all()) == 1
    client = app.test_client()
    csrf = client.get("/api/v1/auth/csrf").get_json()["data"]["csrf_token"]
    login = client.post(
        "/api/v1/auth/login",
        json={
            "username": "bootstrap-teacher",
            "password": "test-password-123",
        },
        headers={"X-CSRF-Token": csrf},
    )
    assert login.status_code == 200
    health = client.get("/api/v1/health")
    assert health.status_code == 200
    assert health.get_json()["data"]["status"] == "healthy"


def test_teacher_only_bootstrap_does_not_depend_on_auto_create(tmp_path):
    database_path = tmp_path / "teacher-only.db"
    app = create_app(_config(database_path))
    with app.app_context():
        db.create_all()
    env = os.environ.copy()
    env.update(
        {
            "SECRET_KEY": "teacher-only-secret",
            "DATABASE_URL": f"sqlite:///{database_path}",
            "AUTO_CREATE_DB": "false",
            "TEACHER_USERNAME": "teacher-only",
            "TEACHER_PASSWORD": "test-password-123",
            "TEACHER_MUST_CHANGE_PASSWORD": "false",
        }
    )
    result = subprocess.run(
        [sys.executable, "-m", "scripts.bootstrap_teacher"],
        cwd=Path(__file__).resolve().parents[1],
        env=env,
        check=False,
        capture_output=True,
        text=True,
    )

    assert result.returncode == 0, result.stderr
    with app.app_context():
        teacher = db.session.execute(
            db.select(Teacher).filter_by(username="teacher-only")
        ).scalar_one()
        assert teacher.is_active is True


def test_container_health_rejects_degraded_model_by_default():
    from scripts.healthcheck import health_payload_is_ready

    degraded = {
        "data": {
            "status": "degraded",
            "checks": {"database": {"status": "ok"}},
        }
    }

    assert health_payload_is_ready(degraded, allow_degraded=False) is False
    assert health_payload_is_ready(degraded, allow_degraded=True) is True
    assert (
        health_payload_is_ready(
            {
                "data": {
                    "status": "unavailable",
                    "checks": {"database": {"status": "unavailable"}},
                }
            },
            allow_degraded=True,
        )
        is False
    )
