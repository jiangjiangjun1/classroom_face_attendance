from __future__ import annotations

import re
from io import BytesIO

from openpyxl import Workbook
from openpyxl.cell.cell import ILLEGAL_CHARACTERS_RE
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter

from .extensions import db
from .models import AttendanceTask
from .services.attendance import AttendanceOperationError, attendance_rows
from .services.time import shanghai_isoformat


STATUS_LABELS = {
    "present": "已签到",
    "absent": "缺勤",
    "unregistered": "未注册",
    "consent_missing": "未同意",
    "template_unavailable": "人脸不可用",
    "recognition_failed": "识别失败",
    "excused": "免考勤",
    "revoked": "已撤销",
    "corrected": "已纠正",
}

HEADERS = [
    "学号",
    "姓名",
    "考勤状态",
    "状态代码",
    "记录来源",
    "课程名称",
    "任务公开ID",
    "打卡时间",
    "相似度",
    "模型版本",
    "最近尝试时间",
    "错误码",
    "请求ID",
    "调整前状态",
    "调整后状态",
    "调整原因",
    "调整教师ID",
    "调整时间",
]

_GENERATED_TOKEN = re.compile(r"^[A-Za-z0-9_-]{1,64}$")


def _safe_text(value) -> str | None:
    if value is None:
        return None
    text = ILLEGAL_CHARACTERS_RE.sub("", str(value))
    if text.lstrip().startswith(("=", "+", "-", "@")):
        return f"'{text}"
    return text


def _safe_generated_token(value) -> str | None:
    if value is None:
        return None
    text = ILLEGAL_CHARACTERS_RE.sub("", str(value))
    if _GENERATED_TOKEN.fullmatch(text):
        return text
    return _safe_text(text)


def _display_time(value: str | None) -> str | None:
    return shanghai_isoformat(value)


def export_attendance(task_id: int) -> bytes:
    task = db.session.get(AttendanceTask, task_id)
    if task is None:
        raise AttendanceOperationError(10004, "任务不存在", 404)
    rows = attendance_rows(task_id)

    workbook = Workbook()
    sheet = workbook.active
    sheet.title = "考勤结果"
    sheet.freeze_panes = "A2"
    sheet.append(HEADERS)
    for cell in sheet[1]:
        cell.font = Font(bold=True, color="FFFFFF")
        cell.fill = PatternFill("solid", fgColor="496D57")
        cell.alignment = Alignment(horizontal="center", vertical="center")

    for row in rows:
        adjustment = row["adjustment"] or {}
        sheet.append(
            [
                _safe_text(row["student_no"]),
                _safe_text(row["name"]),
                _safe_text(STATUS_LABELS.get(row["status"], row["status"])),
                _safe_text(row["status"]),
                _safe_text(row["source"]),
                _safe_text(task.course_name),
                _safe_generated_token(task.public_id),
                _display_time(row["checked_at"]),
                row["similarity"],
                _safe_text(row["model_version"]),
                _display_time(row["last_attempt_at"]),
                row["last_error_code"],
                _safe_text(row["last_request_id"]),
                _safe_text(adjustment.get("old_status")),
                _safe_text(adjustment.get("new_status")),
                _safe_text(adjustment.get("reason")),
                adjustment.get("teacher_id"),
                _display_time(adjustment.get("created_at")),
            ]
        )

    widths = [18, 16, 14, 22, 16, 24, 36, 20, 12, 24, 20, 10, 32, 16, 16, 28, 14, 20]
    for index, width in enumerate(widths, start=1):
        sheet.column_dimensions[get_column_letter(index)].width = width
    if sheet.max_row > 1:
        sheet.auto_filter.ref = sheet.dimensions

    output = BytesIO()
    workbook.save(output)
    return output.getvalue()
