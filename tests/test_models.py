import pytest
from datetime import datetime
from sqlalchemy.exc import IntegrityError

from app.extensions import db
from app.models import (
    AttendanceRecord,
    AttendanceTask,
    ClassGroup,
    ClassStudent,
    Student,
    Teacher,
)
from app.security import hash_password


def test_student_number_is_globally_unique(app):
    with app.app_context():
        db.session.add_all(
            [
                Student(student_no="20260001", name="甲"),
                Student(student_no="20260001", name="乙"),
            ]
        )
        with pytest.raises(IntegrityError):
            db.session.commit()
        db.session.rollback()


def test_class_roster_pair_is_unique(app):
    with app.app_context():
        teacher = Teacher(username="owner", password_hash=hash_password("password"))
        class_group = ClassGroup(
            class_code="CS-01", name="计算机 1 班", teacher=teacher
        )
        student = Student(student_no="20260002", name="陈思远")
        db.session.add_all([teacher, class_group, student])
        db.session.flush()
        db.session.add_all(
            [
                ClassStudent(class_id=class_group.id, student_id=student.id),
                ClassStudent(class_id=class_group.id, student_id=student.id),
            ]
        )
        with pytest.raises(IntegrityError):
            db.session.commit()
        db.session.rollback()


def test_attendance_record_task_student_pair_is_unique(app):
    with app.app_context():
        teacher = Teacher(username="owner2", password_hash=hash_password("password"))
        class_group = ClassGroup(
            class_code="CS-02", name="计算机 2 班", teacher=teacher
        )
        student = Student(student_no="20260003", name="林可欣")
        task = AttendanceTask(
            public_id="pub-test",
            class_group=class_group,
            teacher=teacher,
            course_name="数据库",
            start_at=datetime.fromisoformat("2026-11-28T09:00:00"),
            end_at=datetime.fromisoformat("2026-11-28T09:15:00"),
        )
        db.session.add_all([teacher, class_group, student, task])
        db.session.flush()
        db.session.add_all(
            [
                AttendanceRecord(task_id=task.id, student_id=student.id),
                AttendanceRecord(task_id=task.id, student_id=student.id),
            ]
        )
        with pytest.raises(IntegrityError):
            db.session.commit()
        db.session.rollback()


def test_sqlite_foreign_keys_are_enforced(app):
    with app.app_context():
        db.session.add(
            ClassStudent(class_id=9999, student_id=9999)
        )
        with pytest.raises(IntegrityError):
            db.session.commit()
        db.session.rollback()
