import io

import pytest
from openpyxl import Workbook

from app import create_app
from app.extensions import db
from app.security import ensure_teacher


@pytest.fixture()
def app():
    app = create_app(
        {
            "TESTING": True,
            "SECRET_KEY": "test-secret",
            "SQLALCHEMY_DATABASE_URI": "sqlite:///:memory:",
            "TEACHER_USERNAME": "teacher",
            "TEACHER_PASSWORD": "test-password-123",
            "TEACHER_MUST_CHANGE_PASSWORD": False,
            "SESSION_COOKIE_SECURE": False,
            "FACE_ENGINE": "mock",
            "FACE_ALLOW_MOCK": True,
            "FACE_MODEL_VERSION": "mock-v1",
        }
    )
    with app.app_context():
        db.create_all()
        ensure_teacher(app)
    yield app
    with app.app_context():
        db.session.remove()
        db.drop_all()


@pytest.fixture()
def client(app):
    return app.test_client()


@pytest.fixture()
def logged_in_client(client):
    csrf_token = client.get("/api/v1/auth/csrf").get_json()["data"]["csrf_token"]
    client.csrf_headers = {"X-CSRF-Token": csrf_token}
    response = client.post(
        "/api/v1/auth/login",
        json={"username": "teacher", "password": "test-password-123"},
        headers=client.csrf_headers,
    )
    assert response.status_code == 200
    return client


@pytest.fixture()
def roster_workbook():
    workbook = Workbook()
    sheet = workbook.active
    sheet.append(["学号", "姓名"])
    sheet.append(["2550307103", "陈思远"])
    sheet.append(["2550307104", "林可欣"])
    stream = io.BytesIO()
    workbook.save(stream)
    stream.seek(0)
    return stream
