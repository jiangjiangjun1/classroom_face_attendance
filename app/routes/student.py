from __future__ import annotations

from flask import Blueprint, current_app, g, request, session
from sqlalchemy.exc import IntegrityError

from ..audit import write_audit
from ..extensions import db
from ..models import (
    ClassStudent,
    ConsentRecord,
    FaceTemplate,
    Student,
    WechatIdentity,
    utcnow,
)
from ..responses import json_response
from ..security import student_required, wechat_session_required
from ..services.privacy import revoke_active_consent
from ..services.time import utc_isoformat
from ..services.tokens import active_enrollment_token, consume_enrollment_token
from ..wechat import WechatError, create_wechat_client


bp = Blueprint("student", __name__, url_prefix="/api/v1/student")


def _student_data(student: Student, include_classes: bool = False) -> dict:
    data = {
        "student_id": student.id,
        "student_no": student.student_no,
        "name": student.name,
    }
    if include_classes:
        rows = db.session.execute(
            db.select(ClassStudent)
            .filter_by(student_id=student.id, is_active=True)
            .order_by(ClassStudent.created_at)
        ).scalars()
        data["classes"] = [
            {
                "class_id": row.class_group.id,
                "class_code": row.class_group.class_code,
                "name": row.class_group.name,
            }
            for row in rows
        ]
    return data


def _bound_student() -> Student | None:
    student_id = session.get("student_id")
    if not student_id:
        return None
    return db.session.get(Student, student_id)


@bp.post("/session")
def create_student_session():
    payload = request.get_json(silent=True) or {}
    code = str(payload.get("code", "")).strip()
    if not code:
        return json_response(10001, "微信登录 code 不能为空", http_status=400)
    try:
        openid = create_wechat_client(current_app.config).exchange_code(code)
    except (WechatError, RuntimeError, ValueError):
        return json_response(40001, "微信登录失败", http_status=502)

    identity = db.session.execute(
        db.select(WechatIdentity).filter_by(openid=openid)
    ).scalar_one_or_none()
    session["student_openid"] = openid
    if identity:
        student = db.session.get(Student, identity.student_id)
        if not student or student.status != "active":
            session.pop("student_id", None)
            return json_response(10002, "学生账号不可用", http_status=401)
        session["student_id"] = student.id
        return json_response(
            data={"bound": True, "student": _student_data(student, True)}
        )
    session.pop("student_id", None)
    return json_response(data={"bound": False})


@bp.get("/session")
def get_student_session():
    student = _bound_student()
    if not student or not session.get("student_openid"):
        return json_response(data={"bound": False})
    identity = db.session.execute(
        db.select(WechatIdentity).filter_by(
            student_id=student.id,
            openid=session.get("student_openid"),
        )
    ).scalar_one_or_none()
    if not identity:
        session.pop("student_id", None)
        return json_response(data={"bound": False})
    return json_response(
        data={"bound": True, "student": _student_data(student, True)}
    )


@bp.post("/bind")
@wechat_session_required
def bind_student():
    payload = request.get_json(silent=True) or {}
    raw_token = str(payload.get("token", "")).strip()
    if not raw_token:
        return json_response(10001, "绑定令牌不能为空", http_status=400)

    openid = session["student_openid"]
    existing_identity = db.session.execute(
        db.select(WechatIdentity).filter_by(openid=openid)
    ).scalar_one_or_none()
    if existing_identity:
        return json_response(40005, "当前微信已绑定学生", http_status=409)

    token = active_enrollment_token(raw_token)
    if not token:
        return json_response(40004, "绑定令牌已失效", http_status=410)
    if db.session.execute(
        db.select(WechatIdentity).filter_by(student_id=token.student_id)
    ).scalar_one_or_none():
        return json_response(40005, "该学生已绑定微信", http_status=409)

    try:
        if not consume_enrollment_token(
            raw_token, str(token.student_id), commit=False
        ):
            db.session.rollback()
            return json_response(40004, "绑定令牌已失效", http_status=410)
        identity = WechatIdentity(student_id=token.student_id, openid=openid)
        db.session.add(identity)
        db.session.commit()
    except IntegrityError:
        db.session.rollback()
        return json_response(40005, "微信或学生已被绑定", http_status=409)

    student = db.session.get(Student, identity.student_id)
    if not student:
        session.pop("student_id", None)
        return json_response(40005, "学生不存在", http_status=404)
    session["student_id"] = student.id
    return json_response(data=_student_data(student, True))


@bp.get("/me")
@student_required
def student_me():
    return json_response(data=_student_data(g.student, True))


@bp.get("/consent")
@student_required
def get_consent():
    notice_version = str(current_app.config["CONSENT_NOTICE_VERSION"])
    record = db.session.execute(
        db.select(ConsentRecord)
        .filter_by(
            student_id=g.student.id,
            notice_version=notice_version,
            revoked_at=None,
        )
        .order_by(ConsentRecord.granted_at.desc())
    ).scalars().first()
    return json_response(
        data={
            "notice_version": notice_version,
            "granted": record is not None,
            "granted_at": utc_isoformat(record.granted_at) if record else None,
        }
    )


@bp.post("/consent")
@student_required
def grant_consent():
    payload = request.get_json(silent=True) or {}
    notice_version = str(payload.get("notice_version", "")).strip()
    expected_version = str(current_app.config["CONSENT_NOTICE_VERSION"])
    if notice_version != expected_version:
        return json_response(10001, "知情同意版本无效", http_status=400)
    if payload.get("accepted") is not True:
        return json_response(10001, "必须明确同意人脸处理告知", http_status=400)

    record = db.session.execute(
        db.select(ConsentRecord)
        .filter_by(
            student_id=g.student.id,
            notice_version=notice_version,
            revoked_at=None,
        )
        .order_by(ConsentRecord.granted_at.desc())
    ).scalars().first()
    if not record:
        record = ConsentRecord(
            student_id=g.student.id,
            notice_version=notice_version,
            granted_at=utcnow(),
        )
        db.session.add(record)
        db.session.flush()
        write_audit(
            "privacy.consent_granted",
            str(g.student.id),
            "student",
            str(g.student.id),
            "success",
            getattr(g, "request_id", None),
            {"notice_version": notice_version},
            actor_type="student",
        )
        db.session.commit()
    return json_response(
        data={
            "notice_version": record.notice_version,
            "granted": True,
            "granted_at": utc_isoformat(record.granted_at),
        }
    )


@bp.post("/consent/revoke")
@student_required
def revoke_consent():
    result = revoke_active_consent(g.student.id)
    return json_response(
        data={
            "consent_revoked": result["consent_revoked"],
            "templates_revoked": result["templates_revoked"],
            "revoked_at": utc_isoformat(result["revoked_at"]),
        }
    )
