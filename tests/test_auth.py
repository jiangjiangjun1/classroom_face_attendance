from app.extensions import db
from app.models import Teacher
from app.security import hash_password, verify_password


def test_password_hash_roundtrip_and_rejects_wrong_password():
    hashed = hash_password("correct horse battery staple")

    assert hashed != "correct horse battery staple"
    assert verify_password(hashed, "correct horse battery staple")
    assert not verify_password(hashed, "wrong password")


def test_login_creates_session_and_me_returns_teacher(client):
    response = client.post(
        "/api/v1/auth/login",
        json={"username": "teacher", "password": "test-password-123"},
    )

    assert response.status_code == 200
    assert response.get_json()["data"]["username"] == "teacher"

    me = client.get("/api/v1/auth/me")
    assert me.status_code == 200
    assert me.get_json()["data"]["username"] == "teacher"


def test_login_rejects_bad_password(client):
    response = client.post(
        "/api/v1/auth/login",
        json={"username": "teacher", "password": "wrong"},
    )

    assert response.status_code == 401
    assert response.get_json()["code"] == 10002


def test_logout_clears_teacher_session(logged_in_client):
    assert logged_in_client.post("/api/v1/auth/logout").status_code == 200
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
    )

    assert response.status_code == 200
    with app.app_context():
        teacher = db.session.execute(
            db.select(Teacher).filter_by(username="teacher")
        ).scalar_one()
        assert response.get_json()["data"]["teacher_id"] == teacher.id
