from app import create_app
from app.extensions import db
from app.models import Teacher
from app.security import ensure_teacher, hash_password, verify_password


def test_password_hash_roundtrip_and_rejects_wrong_password():
    hashed = hash_password("correct horse battery staple")

    assert hashed != "correct horse battery staple"
    assert verify_password(hashed, "correct horse battery staple")
    assert not verify_password(hashed, "wrong password")


def test_login_creates_session_and_me_returns_teacher(client):
    csrf = client.get("/api/v1/auth/csrf").get_json()["data"]["csrf_token"]
    response = client.post(
        "/api/v1/auth/login",
        json={"username": "teacher", "password": "test-password-123"},
        headers={"X-CSRF-Token": csrf},
    )

    assert response.status_code == 200
    assert response.get_json()["data"]["username"] == "teacher"

    me = client.get("/api/v1/auth/me")
    assert me.status_code == 200
    assert me.get_json()["data"]["username"] == "teacher"


def test_login_rejects_bad_password(client):
    csrf = client.get("/api/v1/auth/csrf").get_json()["data"]["csrf_token"]
    response = client.post(
        "/api/v1/auth/login",
        json={"username": "teacher", "password": "wrong"},
        headers={"X-CSRF-Token": csrf},
    )

    assert response.status_code == 401
    assert response.get_json()["code"] == 10002


def test_logout_clears_teacher_session(logged_in_client):
    assert (
        logged_in_client.post(
            "/api/v1/auth/logout", headers=logged_in_client.csrf_headers
        ).status_code
        == 200
    )
    assert logged_in_client.get("/api/v1/auth/me").status_code == 401


def test_teacher_endpoint_requires_login(client):
    response = client.get("/api/v1/classes")

    assert response.status_code == 401
    assert response.get_json()["code"] == 10002


def test_teacher_cannot_manage_another_teachers_class(app, logged_in_client):
    with app.app_context():
        other = Teacher(
            username="other-teacher",
            password_hash=hash_password("strong-password"),
        )
        db.session.add(other)
        db.session.commit()

    response = logged_in_client.post(
        "/api/v1/classes",
        json={"class_code": "CS-OTHER", "name": "其他教师班级", "teacher_id": 999},
        headers=logged_in_client.csrf_headers,
    )

    assert response.status_code == 200
    with app.app_context():
        teacher = db.session.execute(
            db.select(Teacher).filter_by(username="teacher")
        ).scalar_one()
        assert response.get_json()["data"]["teacher_id"] == teacher.id


def test_login_requires_csrf(client):
    response = client.post(
        "/api/v1/auth/login",
        json={"username": "teacher", "password": "test-password-123"},
    )

    assert response.status_code == 403
    assert response.get_json()["code"] == 10003


def test_login_lockout_after_repeated_failures(client):
    csrf = client.get("/api/v1/auth/csrf").get_json()["data"]["csrf_token"]
    headers = {"X-CSRF-Token": csrf}
    for _ in range(5):
        client.post(
            "/api/v1/auth/login",
            json={"username": "teacher", "password": "wrong"},
            headers=headers,
        )

    response = client.post(
        "/api/v1/auth/login",
        json={"username": "teacher", "password": "test-password-123"},
        headers=headers,
    )

    assert response.status_code == 429
    assert response.get_json()["code"] == 40002


def test_forced_password_change_blocks_other_teacher_apis():
    app = create_app(
        {
            "TESTING": True,
            "SECRET_KEY": "test-secret",
            "SQLALCHEMY_DATABASE_URI": "sqlite:///:memory:",
            "TEACHER_USERNAME": "teacher",
            "TEACHER_PASSWORD": "test-password-123",
            "TEACHER_MUST_CHANGE_PASSWORD": True,
            "SESSION_COOKIE_SECURE": False,
        }
    )
    with app.app_context():
        db.create_all()
        ensure_teacher(app)
    client = app.test_client()
    csrf = client.get("/api/v1/auth/csrf").get_json()["data"]["csrf_token"]
    headers = {"X-CSRF-Token": csrf}
    assert (
        client.post(
            "/api/v1/auth/login",
            json={"username": "teacher", "password": "test-password-123"},
            headers=headers,
        ).status_code
        == 200
    )

    blocked = client.get("/api/v1/classes")
    assert blocked.status_code == 403
    assert blocked.get_json()["code"] == 10003

    changed = client.post(
        "/api/v1/auth/change-password",
        json={
            "current_password": "test-password-123",
            "new_password": "a-new-strong-password",
        },
        headers=headers,
    )
    assert changed.status_code == 200
    assert client.get("/api/v1/classes").status_code == 200
