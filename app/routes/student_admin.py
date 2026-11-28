from flask import Blueprint, g

from ..responses import json_response
from ..security import login_required
from ..services.student_admin import StudentAdminNotFound, student_detail


bp = Blueprint("student_admin", __name__, url_prefix="/api/v1/classes")


@bp.get("/<int:class_id>/students/<int:student_id>")
@login_required
def get_student(class_id: int, student_id: int):
    try:
        data = student_detail(g.teacher.id, class_id, student_id)
    except StudentAdminNotFound:
        return json_response(
            10004, "学生不在当前教师班级中", http_status=404
        )
    return json_response(data=data)
