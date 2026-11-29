from io import BytesIO

from flask import Blueprint, current_app, g, request
from openpyxl import load_workbook
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import joinedload

from ..audit import write_audit
from ..extensions import db
from ..models import (
    ClassGroup,
    ClassStudent,
    ConsentRecord,
    FaceTemplate,
    Student,
    WechatIdentity,
)
from ..responses import json_response
from ..security import csrf_required, login_required


bp = Blueprint("roster", __name__, url_prefix="/api/v1/classes")


def _owned_class(class_id: int) -> ClassGroup | None:
    return db.session.execute(
        db.select(ClassGroup).filter_by(
            id=class_id, teacher_id=g.teacher.id, is_active=True
        )
    ).scalar_one_or_none()


def _roster_data(link: ClassStudent) -> dict:
    student = link.student
    return {
        "student_id": student.id,
        "student_no": student.student_no,
        "name": student.name,
        "status": student.status,
    }


def _roster_summaries(
    student_ids: list[int],
) -> tuple[set[int], set[int], dict[int, list[FaceTemplate]]]:
    if not student_ids:
        return set(), set(), {}
    notice_version = str(current_app.config["CONSENT_NOTICE_VERSION"])
    identities = set(
        db.session.execute(
            db.select(WechatIdentity.student_id).where(
                WechatIdentity.student_id.in_(student_ids)
            )
        ).scalars()
    )
    consents = set(
        db.session.execute(
            db.select(ConsentRecord.student_id).where(
                ConsentRecord.student_id.in_(student_ids),
                ConsentRecord.notice_version == notice_version,
                ConsentRecord.revoked_at.is_(None),
            )
        ).scalars()
    )
    templates: dict[int, list[FaceTemplate]] = {}
    for item in (
        db.session.execute(
            db.select(FaceTemplate)
            .where(FaceTemplate.student_id.in_(student_ids))
            .order_by(FaceTemplate.student_id, FaceTemplate.id.desc())
        )
        .scalars()
        .all()
    ):
        templates.setdefault(item.student_id, []).append(item)
    return identities, consents, templates


def _roster_summary_data(
    link: ClassStudent,
    identities: set[int],
    consents: set[int],
    templates: dict[int, list[FaceTemplate]],
) -> dict:
    data = _roster_data(link)
    student_templates = templates.get(link.student_id, [])
    latest_template = student_templates[0] if student_templates else None
    data.update(
        {
            "bound": link.student_id in identities,
            "consent_granted": link.student_id in consents,
            "template_status": (
                latest_template.status if latest_template else None
            ),
            "active_template_count": sum(
                item.status == "active" for item in student_templates
            ),
            "model_version": (
                latest_template.model_version if latest_template else None
            ),
        }
    )
    return data


@bp.get("/<int:class_id>/roster")
@login_required
def list_roster(class_id: int):
    class_group = _owned_class(class_id)
    if not class_group:
        return json_response(10004, "班级不存在", http_status=404)
    rows = (
        db.session.execute(
            db.select(ClassStudent)
            .options(joinedload(ClassStudent.student))
            .filter_by(class_id=class_id, is_active=True)
            .order_by(ClassStudent.created_at)
        )
        .scalars()
        .all()
    )
    student_ids = [row.student_id for row in rows]
    identities, consents, templates = _roster_summaries(student_ids)
    return json_response(
        data=[
            _roster_summary_data(row, identities, consents, templates)
            for row in rows
        ]
    )


@bp.post("/<int:class_id>/roster/students")
@login_required
@csrf_required
def add_roster_student(class_id: int):
    class_group = _owned_class(class_id)
    if class_group is None:
        return json_response(10004, "班级不存在", http_status=404)
    payload = request.get_json(silent=True)
    if not isinstance(payload, dict):
        return json_response(10001, "请求体必须为 JSON 对象", http_status=400)
    student_no_value = payload.get("student_no")
    name_value = payload.get("name")
    if not isinstance(student_no_value, str) or not isinstance(name_value, str):
        return json_response(10001, "学号和姓名不能为空", http_status=400)
    student_no = student_no_value.strip()
    name = name_value.strip()
    if not student_no or not name:
        return json_response(10001, "学号和姓名不能为空", http_status=400)
    student = db.session.execute(
        db.select(Student).filter_by(student_no=student_no)
    ).scalar_one_or_none()
    if student is None:
        student = Student(student_no=student_no, name=name)
        db.session.add(student)
        try:
            db.session.flush()
        except IntegrityError:
            db.session.rollback()
            return json_response(
                10001, "学号与已有学生冲突", http_status=409
            )
    elif student.status != "active" or student.name != name:
        return json_response(10001, "学号与已有学生冲突", http_status=409)
    try:
        link = db.session.execute(
            db.select(ClassStudent).filter_by(
                class_id=class_id, student_id=student.id
            )
        ).scalar_one_or_none()
        if link is not None and link.is_active:
            return json_response(
                10001, "学生已在班级名单中", http_status=409
            )
        if link is None:
            link = ClassStudent(class_id=class_id, student_id=student.id)
            db.session.add(link)
        else:
            link.is_active = True
            link.inactive_at = None
        write_audit(
            "roster.student_added",
            str(g.teacher.id),
            "student",
            str(student.id),
            "success",
            getattr(g, "request_id", None),
            {"class_id": class_id},
            actor_type="teacher",
        )
        db.session.commit()
    except IntegrityError:
        db.session.rollback()
        return json_response(10001, "学生已在班级名单中", http_status=409)
    return json_response(data=_roster_data(link))


@bp.patch("/<int:class_id>/roster/students/<int:student_id>")
@login_required
@csrf_required
def update_roster_student(class_id: int, student_id: int):
    class_group = _owned_class(class_id)
    if class_group is None:
        return json_response(10004, "班级不存在", http_status=404)
    payload = request.get_json(silent=True)
    if not isinstance(payload, dict):
        return json_response(10001, "请求体必须为 JSON 对象", http_status=400)
    name_value = payload.get("name")
    if not isinstance(name_value, str):
        return json_response(10001, "姓名不能为空", http_status=400)
    name = name_value.strip()
    if not name:
        return json_response(10001, "姓名不能为空", http_status=400)
    link = db.session.execute(
        db.select(ClassStudent).filter_by(
            class_id=class_id, student_id=student_id, is_active=True
        )
    ).scalar_one_or_none()
    if link is None:
        return json_response(10004, "学生不在班级名单中", http_status=404)
    link.student.name = name
    write_audit(
        "roster.student_updated",
        str(g.teacher.id),
        "student",
        str(link.student.id),
        "success",
        getattr(g, "request_id", None),
        {"class_id": class_id},
        actor_type="teacher",
    )
    db.session.commit()
    return json_response(data=_roster_data(link))


@bp.post("/<int:class_id>/roster/import")
@login_required
@csrf_required
def import_roster(class_id: int):
    class_group = _owned_class(class_id)
    if not class_group:
        return json_response(10004, "班级不存在", http_status=404)

    upload = request.files.get("file")
    if not upload or not upload.filename:
        return json_response(10001, "请选择 Excel 文件", http_status=400)
    if not upload.filename.lower().endswith(".xlsx"):
        return json_response(10001, "仅支持 .xlsx 文件", http_status=400)

    try:
        workbook = load_workbook(BytesIO(upload.read()), read_only=True, data_only=True)
        sheet = workbook.active
        rows = list(sheet.iter_rows(values_only=True))
    except Exception:
        return json_response(10001, "Excel 文件无法读取", http_status=400)

    if not rows:
        return json_response(10001, "名单为空", http_status=400)
    headers = [str(value).strip() if value is not None else "" for value in rows[0]]
    try:
        student_no_index = headers.index("学号")
        name_index = headers.index("姓名")
    except ValueError:
        return json_response(10001, "表头必须包含学号和姓名", http_status=400)

    parsed: list[tuple[str, str]] = []
    seen: set[str] = set()
    for row_number, row in enumerate(rows[1:], start=2):
        if not row or all(value is None or str(value).strip() == "" for value in row):
            continue
        student_no = (
            str(row[student_no_index]).strip()
            if student_no_index < len(row) and row[student_no_index] is not None
            else ""
        )
        name = (
            str(row[name_index]).strip()
            if name_index < len(row) and row[name_index] is not None
            else ""
        )
        if not student_no:
            return json_response(
                10001, f"第 {row_number} 行学号不能为空", http_status=400
            )
        if not name:
            return json_response(
                10001, f"第 {row_number} 行姓名不能为空", http_status=400
            )
        if student_no in seen:
            return json_response(
                10001, f"第 {row_number} 行学号在文件中重复", http_status=400
            )
        seen.add(student_no)
        parsed.append((student_no, name))

    imported = 0
    skipped = 0
    for student_no, name in parsed:
        student = db.session.execute(
            db.select(Student).filter_by(student_no=student_no)
        ).scalar_one_or_none()
        if student is None:
            student = Student(student_no=student_no, name=name)
            db.session.add(student)
            db.session.flush()
        elif student.name != name:
            return json_response(
                10001,
                f"第 {student_no} 名学生的姓名与已有记录不一致",
                http_status=409,
            )
        existing_link = db.session.execute(
            db.select(ClassStudent).filter_by(
                class_id=class_id, student_id=student.id
            )
        ).scalar_one_or_none()
        if existing_link:
            if not existing_link.is_active:
                existing_link.is_active = True
                existing_link.inactive_at = None
                imported += 1
            else:
                skipped += 1
            continue
        db.session.add(ClassStudent(class_id=class_id, student_id=student.id))
        imported += 1

    db.session.commit()
    return json_response(
        data={"imported": imported, "skipped": skipped, "class_id": class_id}
    )
