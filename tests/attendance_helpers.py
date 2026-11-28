from __future__ import annotations

import base64
import hashlib
import io
import json
import secrets
from datetime import datetime, timedelta

from PIL import Image

from app.extensions import db
from app.models import (
    AttendanceTask,
    ClassGroup,
    ClassStudent,
    FaceTemplate,
    Student,
    Teacher,
    utcnow,
)
from app.services.crypto import TemplateCipher
from app.services.face import MockFaceEngine


TEST_TEMPLATE_KEY = bytes(range(32))


def make_test_image(
    marker: bytes | str = b"default",
    *,
    image_format: str = "PNG",
    size: tuple[int, int] = (8, 8),
) -> bytes:
    """Return a deterministic, genuinely encoded image for route tests."""
    marker_bytes = marker.encode("utf-8") if isinstance(marker, str) else marker
    digest = hashlib.blake2b(marker_bytes, digest_size=3).digest()
    stream = io.BytesIO()
    Image.new("RGB", size, tuple(digest)).save(stream, format=image_format)
    return stream.getvalue()


def configure_attendance_services(app) -> None:
    app.config.update(
        WECHAT_MODE="mock",
        WECHAT_ALLOW_MOCK=True,
        FACE_ENGINE="mock",
        FACE_ALLOW_MOCK=True,
        FACE_MODEL_VERSION="mock-v1",
        FACE_MATCH_THRESHOLD=0.75,
        TEMPLATE_AES_KEY=base64.b64encode(TEST_TEMPLATE_KEY).decode("ascii"),
    )


def create_class(
    app,
    *,
    class_code: str,
    name: str = "考勤测试班",
    teacher_id: int | None = None,
) -> int:
    with app.app_context():
        if teacher_id is None:
            teacher_id = db.session.execute(db.select(Teacher)).scalar_one().id
        class_group = ClassGroup(
            class_code=class_code,
            name=name,
            teacher_id=teacher_id,
        )
        db.session.add(class_group)
        db.session.commit()
        return class_group.id


def create_student(
    app,
    *,
    class_id: int,
    student_no: str,
    name: str = "测试学生",
) -> int:
    with app.app_context():
        student = Student(student_no=student_no, name=name)
        db.session.add(student)
        db.session.flush()
        db.session.add(
            ClassStudent(class_id=class_id, student_id=student.id)
        )
        db.session.commit()
        return student.id


def add_student_to_class(app, *, class_id: int, student_id: int) -> None:
    with app.app_context():
        db.session.add(
            ClassStudent(class_id=class_id, student_id=student_id)
        )
        db.session.commit()


def create_task(
    app,
    *,
    class_id: int,
    teacher_id: int | None = None,
    course_name: str = "软件工程",
    start_at: datetime | None = None,
    end_at: datetime | None = None,
    cancelled_at: datetime | None = None,
) -> tuple[int, str]:
    now = utcnow()
    with app.app_context():
        if teacher_id is None:
            teacher_id = db.session.execute(db.select(Teacher)).scalar_one().id
        task = AttendanceTask(
            public_id=secrets.token_urlsafe(24),
            class_id=class_id,
            teacher_id=teacher_id,
            course_name=course_name,
            start_at=start_at or now - timedelta(minutes=1),
            end_at=end_at or now + timedelta(minutes=30),
            cancelled_at=cancelled_at,
        )
        db.session.add(task)
        db.session.commit()
        return task.id, task.public_id


def issue_token(logged_in_client, student_id: int) -> str:
    response = logged_in_client.post(
        "/api/v1/enrollment-tokens",
        json={"student_id": student_id},
        headers=logged_in_client.csrf_headers,
    )
    assert response.status_code == 200
    return response.get_json()["data"]["token"]


def bind_student_client(app, logged_in_client, *, student_id: int, code: str):
    token = issue_token(logged_in_client, student_id)
    client = app.test_client()
    response = client.post("/api/v1/student/session", json={"code": code})
    assert response.status_code == 200
    response = client.post("/api/v1/student/bind", json={"token": token})
    assert response.status_code == 200
    return client


def grant_consent(client) -> None:
    current = client.get("/api/v1/student/consent")
    assert current.status_code == 200
    notice_version = current.get_json()["data"]["notice_version"]
    response = client.post(
        "/api/v1/student/consent",
        json={"notice_version": notice_version, "accepted": True},
    )
    assert response.status_code == 200


def enroll(client, image_bytes: bytes | None = None) -> None:
    if image_bytes is None:
        image_bytes = make_test_image("enrolled face")
    response = client.post(
        "/api/v1/faces/enroll",
        data={"image": (io.BytesIO(image_bytes), "face.png")},
        content_type="multipart/form-data",
    )
    assert response.status_code == 200


def create_encrypted_template(
    app,
    *,
    student_id: int,
    image_bytes: bytes | None = None,
    model_version: str = "mock-v1",
    status: str = "active",
) -> int:
    if image_bytes is None:
        image_bytes = make_test_image("enrolled face")
    embedding = MockFaceEngine(model_version=model_version).extract(image_bytes)
    encrypted = TemplateCipher(
        TEST_TEMPLATE_KEY,
        student_id=str(student_id),
        model_version=model_version,
    ).encrypt(
        json.dumps(
            {"embedding": embedding, "model_version": model_version},
            separators=(",", ":"),
        )
    )
    with app.app_context():
        template = FaceTemplate(
            student_id=student_id,
            encrypted_blob=encrypted["ciphertext"],
            nonce=encrypted["nonce"],
            tag=encrypted["tag"],
            model_version=model_version,
            sample_no=1,
            status=status,
        )
        db.session.add(template)
        db.session.commit()
        return template.id
