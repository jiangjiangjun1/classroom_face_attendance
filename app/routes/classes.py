from flask import Blueprint, g, request

from ..extensions import db
from ..models import ClassGroup
from ..responses import json_response
from ..security import csrf_required, login_required


bp = Blueprint("classes", __name__, url_prefix="/api/v1/classes")


def class_data(class_group: ClassGroup) -> dict:
    return {
        "id": class_group.id,
        "class_code": class_group.class_code,
        "name": class_group.name,
        "teacher_id": class_group.teacher_id,
        "is_active": class_group.is_active,
    }


@bp.get("")
@login_required
def list_classes():
    classes = db.session.execute(
        db.select(ClassGroup)
        .filter_by(teacher_id=g.teacher.id)
        .order_by(ClassGroup.created_at.desc())
    ).scalars()
    return json_response(data=[class_data(item) for item in classes])


@bp.post("")
@login_required
@csrf_required
def create_class():
    payload = request.get_json(silent=True) or {}
    class_code = str(payload.get("class_code", "")).strip()
    name = str(payload.get("name", "")).strip()
    if not class_code or not name:
        return json_response(
            10001, "class_code 和 name 不能为空", http_status=400
        )
    exists = db.session.execute(
        db.select(ClassGroup).filter_by(class_code=class_code)
    ).scalar_one_or_none()
    if exists:
        return json_response(10001, "班级编号已存在", http_status=409)
    class_group = ClassGroup(
        class_code=class_code, name=name, teacher_id=g.teacher.id
    )
    db.session.add(class_group)
    db.session.commit()
    return json_response(data=class_data(class_group))
