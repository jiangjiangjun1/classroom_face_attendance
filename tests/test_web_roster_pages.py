from __future__ import annotations

import json
import subprocess
from datetime import timedelta
from pathlib import Path

import pytest

from app import web
from app.extensions import db
from app.models import (
    AttendanceAttempt,
    AttendanceRecord,
    AttendanceTask,
    ConsentRecord,
    FaceTemplate,
    Teacher,
    utcnow,
)
from tests.attendance_helpers import create_class, create_student


def _run_classes_module(script: str) -> dict:
    module_url = (
        Path(__file__).resolve().parents[1]
        / "app/static/admin/classes.js"
    ).as_uri()
    harness = f"""
class FakeNode {{
  constructor() {{
    this.children = [];
    this.dataset = {{}};
    this.hidden = false;
    this.textContent = "";
    this.value = "";
    this.classList = {{ toggle() {{}}, add() {{}}, remove() {{}} }};
  }}
  append(...children) {{
    this.children.push(...children);
  }}
  replaceChildren(...children) {{
    this.children = [...children];
  }}
  addEventListener() {{}}
  setAttribute() {{}}
  removeAttribute() {{}}
  focus() {{}}
  querySelector() {{
    return null;
  }}
}}
const elements = new Map();
const element = (selector) => {{
  if (!elements.has(selector)) {{
    elements.set(selector, new FakeNode());
  }}
  return elements.get(selector);
}};
globalThis.document = {{
  querySelector(selector) {{
    if (selector === "#classes-page" || selector === "#roster-import-page") {{
      return null;
    }}
    return element(selector);
  }},
  querySelectorAll() {{
    return [];
  }},
  createElement() {{
    return new FakeNode();
  }},
  getElementById() {{
    return null;
  }},
}};
const classesModule = await import({json.dumps(module_url)});
{script}
"""
    result = subprocess.run(
        [
            "node",
            "--experimental-default-type=module",
            "--input-type=module",
            "-e",
            harness,
        ],
        cwd=Path(__file__).resolve().parents[1],
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0, result.stderr
    return json.loads(result.stdout)


def _teacher_id(app) -> int:
    with app.app_context():
        return db.session.execute(db.select(Teacher)).scalar_one().id


def _create_task(
    app,
    *,
    class_id: int,
    teacher_id: int,
    course_name: str,
    start_at,
) -> AttendanceTask:
    with app.app_context():
        task = AttendanceTask(
            public_id=f"web-task-{course_name}-{start_at.timestamp()}",
            class_id=class_id,
            teacher_id=teacher_id,
            course_name=course_name,
            start_at=start_at,
            end_at=start_at + timedelta(hours=1),
        )
        db.session.add(task)
        db.session.commit()
        task_id = task.id
    with app.app_context():
        return db.session.get(AttendanceTask, task_id)


def _grant_consent_and_template(app, *, student_id: int) -> None:
    with app.app_context():
        db.session.add(
            ConsentRecord(
                student_id=student_id,
                notice_version=str(app.config["CONSENT_NOTICE_VERSION"]),
                granted_at=utcnow(),
            )
        )
        db.session.add(
            FaceTemplate(
                student_id=student_id,
                encrypted_blob="test-ciphertext",
                nonce="test-nonce",
                tag="test-tag",
                model_version=str(app.config["FACE_MODEL_VERSION"]),
                sample_no=1,
                status="active",
            )
        )
        db.session.commit()


def _dashboard_fixture(app) -> tuple[int, int, int, int, int, int, int]:
    teacher_id = _teacher_id(app)
    now = utcnow()
    alpha_id = create_class(app, class_code="WEB-DASH-A", name="一班")
    beta_id = create_class(app, class_code="WEB-DASH-B", name="二班")
    alpha_one = create_student(
        app, class_id=alpha_id, student_no="WEB-DASH-1", name="甲一"
    )
    alpha_two = create_student(
        app, class_id=alpha_id, student_no="WEB-DASH-2", name="甲二"
    )
    alpha_three = create_student(
        app, class_id=alpha_id, student_no="WEB-DASH-3", name="甲三"
    )
    beta_one = create_student(
        app, class_id=beta_id, student_no="WEB-DASH-4", name="乙一"
    )
    _grant_consent_and_template(app, student_id=alpha_one)
    _grant_consent_and_template(app, student_id=beta_one)
    with app.app_context():
        db.session.add(
            ConsentRecord(
                student_id=alpha_two,
                notice_version=str(app.config["CONSENT_NOTICE_VERSION"]),
                granted_at=utcnow(),
            )
        )
        db.session.commit()

    alpha_task = _create_task(
        app,
        class_id=alpha_id,
        teacher_id=teacher_id,
        course_name="软件工程",
        start_at=now - timedelta(hours=2),
    )
    beta_task = _create_task(
        app,
        class_id=beta_id,
        teacher_id=teacher_id,
        course_name="数据库",
        start_at=now - timedelta(hours=1),
    )
    future_task = _create_task(
        app,
        class_id=alpha_id,
        teacher_id=teacher_id,
        course_name="未来课程",
        start_at=now + timedelta(hours=2),
    )
    old_task = _create_task(
        app,
        class_id=beta_id,
        teacher_id=teacher_id,
        course_name="历史课程",
        start_at=now - timedelta(days=10),
    )
    with app.app_context():
        other = Teacher(username="dashboard-other", password_hash="not-used")
        db.session.add(other)
        db.session.commit()
        other_id = other.id
    other_class_id = create_class(
        app,
        class_code="WEB-DASH-OTHER",
        name="其他教师班级",
        teacher_id=other_id,
    )
    other_student = create_student(
        app,
        class_id=other_class_id,
        student_no="WEB-DASH-OTHER-1",
        name="其他教师学生",
    )
    other_task = _create_task(
        app,
        class_id=other_class_id,
        teacher_id=other_id,
        course_name="越权课程",
        start_at=now - timedelta(minutes=30),
    )
    with app.app_context():
        db.session.add(
            AttendanceRecord(
                task_id=alpha_task.id,
                student_id=alpha_one,
                status="present",
                source="face",
                checked_at=utcnow(),
                similarity=0.92,
                model_version=str(app.config["FACE_MODEL_VERSION"]),
            )
        )
        db.session.add(
            AttendanceAttempt(
                task_id=beta_task.id,
                student_id=beta_one,
                attempted_at=utcnow(),
                result_status="recognition_failed",
                request_id="dashboard-recognition-failed",
            )
        )
        db.session.add(
            AttendanceRecord(
                task_id=other_task.id,
                student_id=other_student,
                status="present",
                source="face",
                checked_at=utcnow(),
                similarity=0.99,
                model_version=str(app.config["FACE_MODEL_VERSION"]),
            )
        )
        db.session.add(
            AttendanceRecord(
                task_id=future_task.id,
                student_id=alpha_one,
                status="recognition_failed",
                source="face",
                checked_at=utcnow(),
                similarity=0.42,
                model_version=str(app.config["FACE_MODEL_VERSION"]),
            )
        )
        db.session.commit()
    return (
        teacher_id,
        alpha_task.id,
        beta_task.id,
        future_task.id,
        old_task.id,
        other_task.id,
        alpha_three,
    )


def test_dashboard_renders_metrics_and_task_root(logged_in_client):
    response = logged_in_client.get("/admin")
    body = response.get_data(as_text=True)

    assert response.status_code == 200
    assert "本周任务" in body
    assert 'id="dashboard-metrics"' in body
    assert 'id="recent-tasks"' in body
    assert "/static/admin/dashboard.js" in body


def test_dashboard_snapshot_excludes_future_tasks_from_seven_day_metrics(app):
    teacher_id, *task_ids = _dashboard_fixture(app)
    (
        alpha_task_id,
        beta_task_id,
        future_task_id,
        old_task_id,
        other_task_id,
        _,
    ) = task_ids

    with app.app_context():
        snapshot = web._dashboard_snapshot(teacher_id)

    assert snapshot["metrics"] == {
        "task_count": 2,
        "student_count": 4,
        "recognition_failed": 1,
        "unregistered": 2,
    }
    assert [item["task"].id for item in snapshot["recent"]] == [
        future_task_id,
        beta_task_id,
        alpha_task_id,
        old_task_id,
    ]
    assert all(item["task"].id != other_task_id for item in snapshot["recent"])
    assert snapshot["recent"][1]["state"] == "closed"


def test_dashboard_page_renders_teacher_owned_recent_tasks(
    app, logged_in_client
):
    _dashboard_fixture(app)

    response = logged_in_client.get("/admin")
    body = response.get_data(as_text=True)

    assert response.status_code == 200
    assert "软件工程" in body
    assert "数据库" in body
    assert "历史课程" in body
    assert "越权课程" not in body
    assert 'data-metric="task_count"' in body
    assert 'data-metric="student_count"' in body
    assert 'data-metric="recognition_failed"' in body
    assert 'data-metric="unregistered"' in body


def test_dashboard_page_exposes_scheduled_task_filter(
    app, logged_in_client
):
    _dashboard_fixture(app)

    response = logged_in_client.get("/admin")
    body = response.get_data(as_text=True)

    assert response.status_code == 200
    assert 'data-filter="scheduled"' in body
    assert ">待开始</button>" in body


def test_classes_page_contains_roster_and_t04_regions(logged_in_client):
    response = logged_in_client.get("/admin/classes")
    body = response.get_data(as_text=True)

    assert response.status_code == 200
    assert 'id="class-selector"' in body
    assert 'id="roster-table"' in body
    assert 'id="student-detail-drawer"' in body
    assert "导入 Excel" in body
    assert "/static/admin/classes.js" in body


def test_classes_page_preserves_selected_class_from_query(app, logged_in_client):
    class_id = create_class(app, class_code="WEB-CLASS-SELECT", name="前端班")

    response = logged_in_client.get(f"/admin/classes?class_id={class_id}")
    body = response.get_data(as_text=True)

    assert response.status_code == 200
    assert f'data-selected-class-id="{class_id}"' in body
    assert "前端班" in body


def test_import_page_contains_upload_and_preview(app, logged_in_client):
    create_class(app, class_code="WEB-IMPORT", name="导入班")

    response = logged_in_client.get("/admin/classes/import")
    body = response.get_data(as_text=True)

    assert response.status_code == 200
    assert 'id="roster-import-form"' in body
    assert 'id="import-result"' in body
    assert 'enctype="multipart/form-data"' in body
    assert "导入班" in body
    assert "/static/admin/classes.js" in body


@pytest.mark.parametrize(
    "path",
    ["/admin/classes", "/admin/classes/import"],
)
def test_roster_pages_redirect_anonymous_users(client, path):
    response = client.get(path)

    assert response.status_code == 302
    assert response.headers["Location"] == "/admin/login"


def test_classes_module_uses_existing_roster_and_t04_apis(client):
    response = client.get("/static/admin/classes.js")
    body = response.get_data(as_text=True)

    assert response.status_code == 200
    for fragment in (
        "/api/v1/classes",
        "/roster",
        "/api/v1/enrollment-tokens",
        "/roster/students",
        "/students/${student.student_id}",
        "/templates/activate",
        "/templates/deactivate",
        "/re-enrollment",
        "/unbind",
    ):
        assert fragment in body
    assert "new FormData(form)" in body
    assert "window.confirm" in body
    assert "reason" in body


def test_classes_module_uses_active_template_count_for_roster_status():
    result = _run_classes_module(
        """
classesModule.renderRoster([
  {
    student_id: 7,
    student_no: "ROSTER-7",
    name: "活跃模板学生",
    bound: true,
    consent_granted: true,
    template_status: "inactive",
    active_template_count: 1,
  },
]);
const row = elements.get("#roster-body").children[0];
const status = row.children[3].children[0];
console.log(JSON.stringify({
  text: status.textContent,
  className: status.className,
}));
"""
    )

    assert result == {
        "text": "可用 · 1",
        "className": "state-chip state-chip--ok",
    }


def test_t04_drawer_renders_current_teacher_class_memberships():
    result = _run_classes_module(
        """
classesModule.renderDrawer({
  student_id: 7,
  student_no: "DETAIL-7",
  name: "多班学生",
  classes: [
    { id: 1, class_code: "ALPHA", name: "Alpha" },
    { id: 2, class_code: "BETA", name: "Beta" },
  ],
  binding: { bound: true },
  consent: { granted: true },
  templates: [],
  timeline: [],
});
const summary = elements
  .get("#t04-summary")
  .children.map((item) => [
    item.children[0].textContent,
    item.children[1].textContent,
  ]);
console.log(JSON.stringify(Object.fromEntries(summary)));
"""
    )

    assert result["所属班级"] == "Alpha、Beta"


def test_placeholder_class_shows_selection_prompt_in_empty_roster():
    result = _run_classes_module(
        """
await classesModule.loadRoster(null);
console.log(JSON.stringify({
  title: elements.get("#roster-empty-title").textContent,
  copy: elements.get("#roster-empty-copy").textContent,
  hidden: elements.get("#roster-empty").hidden,
}));
"""
    )

    assert result == {
        "title": "请选择班级",
        "copy": "选择班级后查看学生名单和身份状态。",
        "hidden": False,
    }


def test_dashboard_module_filters_metrics_and_updates_recent_links(client):
    response = client.get("/static/admin/dashboard.js")
    body = response.get_data(as_text=True)

    assert response.status_code == 200
    assert "dashboard-metrics" in body
    assert "recent-tasks" in body
    assert "data-filter" in body
    assert "href" in body
