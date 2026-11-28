from __future__ import annotations

import json

from flask import Blueprint, current_app, g, request
from sqlalchemy import func

from ..extensions import db
from ..models import ConsentRecord, FaceTemplate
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
    existing_active = [
        template for template in existing_templates if template.status == "active"
    ]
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
        engine = create_face_engine(current_app.config)
        if existing_templates and not consume_enrollment_token(
            str(request.form.get("enrollment_token", "")).strip(),
            str(g.student.id),
            commit=False,
        ):
            db.session.rollback()
            return json_response(
                40007,
                "重新采集人脸需要有效的教师令牌",
                http_status=409,
            )
        embedding = normalize_embedding(engine.extract(image_bytes))
        cipher = TemplateCipher(
            current_app.config.get("TEMPLATE_AES_KEY"),
            student_id=str(g.student.id),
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
        max_sample = db.session.execute(
            db.select(func.max(FaceTemplate.sample_no)).filter_by(
                student_id=g.student.id
            )
        ).scalar()
        for template in existing_active:
            template.status = "replaced"
        template = FaceTemplate(
            student_id=g.student.id,
            encrypted_blob=encrypted["ciphertext"],
            nonce=encrypted["nonce"],
            tag=encrypted["tag"],
            model_version=engine.model_version,
            sample_no=int(max_sample or 0) + 1,
            status="active",
        )
        db.session.add(template)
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
