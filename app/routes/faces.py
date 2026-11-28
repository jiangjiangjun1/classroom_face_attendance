from __future__ import annotations

import json

from flask import Blueprint, current_app, g, request, session
from sqlalchemy import func

from ..audit import write_audit
from ..extensions import db
from ..models import (
    ConsentRecord,
    FaceTemplate,
    Student,
    WechatIdentity,
)
from ..responses import json_response
from ..security import student_required
from ..services.crypto import TemplateCipher
from ..services.face import (
    FaceValidationError,
    ImageValidationError,
    ModelUnavailableError,
    create_face_engine,
    normalize_embedding,
    validate_image_bytes,
)
from ..services.tokens import active_enrollment_token, consume_enrollment_token


bp = Blueprint("faces", __name__, url_prefix="/api/v1/faces")


def _begin_immediate() -> None:
    db.session.rollback()
    if db.session.get_bind().dialect.name == "sqlite":
        db.session.execute(db.text("BEGIN IMMEDIATE"))
    else:
        db.session.begin()


@bp.post("/enroll")
@student_required
def enroll_face():
    notice_version = str(current_app.config["CONSENT_NOTICE_VERSION"])
    consent = db.session.execute(
        db.select(ConsentRecord)
        .filter_by(
            student_id=g.student.id,
            notice_version=notice_version,
            revoked_at=None,
        )
        .order_by(ConsentRecord.granted_at.desc())
    ).scalars().first()
    if not consent:
        return json_response(40006, "请先完成当前版本人脸处理同意", http_status=409)

    upload = request.files.get("image")
    if not upload or not upload.filename:
        return json_response(10001, "请上传人脸照片", http_status=400)
    image_bytes = upload.read()
    if not image_bytes:
        return json_response(10001, "人脸照片不能为空", http_status=400)
    try:
        validate_image_bytes(image_bytes)
    except ImageValidationError as exc:
        return json_response(40001, str(exc), http_status=400)

    existing_templates = db.session.execute(
        db.select(FaceTemplate)
        .filter_by(student_id=g.student.id)
        .order_by(FaceTemplate.id.desc())
    ).scalars().all()
    if existing_templates:
        raw_token = str(request.form.get("enrollment_token", "")).strip()
        token = active_enrollment_token(raw_token)
        if not token or token.student_id != g.student.id:
            return json_response(
                40007,
                "重新采集人脸需要有效的教师令牌",
                http_status=409,
            )

    try:
        student_id = g.student.id
        # Do not hold a read transaction across model inference.
        db.session.rollback()
        engine = create_face_engine(current_app.config)
        embedding = normalize_embedding(engine.extract(image_bytes))
        cipher = TemplateCipher(
            current_app.config.get("TEMPLATE_AES_KEY"),
            student_id=str(student_id),
            model_version=engine.model_version,
        )
        encrypted = cipher.encrypt(
            json.dumps(
                {
                    "embedding": embedding,
                    "model_version": engine.model_version,
                },
                separators=(",", ":"),
            )
        )

        _begin_immediate()
        student = db.session.get(Student, student_id)
        identity = db.session.execute(
            db.select(WechatIdentity).filter_by(
                student_id=student_id,
                openid=session.get("student_openid"),
            )
        ).scalar_one_or_none()
        if student is None or student.status != "active" or identity is None:
            db.session.rollback()
            return json_response(10002, "学生账号不可用", http_status=401)

        current_consent = db.session.execute(
            db.select(ConsentRecord.id)
            .filter_by(
                student_id=student_id,
                notice_version=notice_version,
                revoked_at=None,
            )
            .limit(1)
        ).scalar_one_or_none()
        if current_consent is None:
            db.session.rollback()
            return json_response(
                40006,
                "请先完成当前版本人脸处理同意",
                http_status=409,
            )

        current_templates = db.session.execute(
            db.select(FaceTemplate)
            .filter_by(student_id=student_id)
            .order_by(FaceTemplate.id)
        ).scalars().all()
        raw_token = str(request.form.get("enrollment_token", "")).strip()
        if current_templates and not consume_enrollment_token(
            raw_token,
            str(student_id),
            commit=False,
        ):
            db.session.rollback()
            return json_response(
                40007,
                "重新采集人脸需要有效的教师令牌",
                http_status=409,
            )

        existing_active = [
            current
            for current in current_templates
            if current.status == "active"
        ]
        max_sample = db.session.execute(
            db.select(func.max(FaceTemplate.sample_no)).filter_by(
                student_id=student_id
            )
        ).scalar()
        for template in existing_active:
            template.status = "replaced"
        template = FaceTemplate(
            student_id=student_id,
            encrypted_blob=encrypted["ciphertext"],
            nonce=encrypted["nonce"],
            tag=encrypted["tag"],
            model_version=engine.model_version,
            sample_no=int(max_sample or 0) + 1,
            status="active",
        )
        db.session.add(template)
        db.session.flush()
        write_audit(
            "faces.template_activated",
            str(student_id),
            "face_template",
            str(template.id),
            "success",
            getattr(g, "request_id", None),
            {
                "model_version": engine.model_version,
                "dimension": len(embedding),
                "replaced_templates": len(existing_active),
            },
            actor_type="student",
        )
        db.session.commit()
    except FaceValidationError as exc:
        db.session.rollback()
        return json_response(40008, str(exc), http_status=422)
    except ModelUnavailableError:
        db.session.rollback()
        return json_response(40009, "人脸模型暂不可用，请稍后重试", http_status=503)
    except (RuntimeError, TypeError, ValueError):
        db.session.rollback()
        return json_response(40009, "人脸服务配置不可用", http_status=503)

    return json_response(
        data={
            "template_id": template.id,
            "status": template.status,
            "model_version": template.model_version,
            "dimension": len(embedding),
        }
    )
