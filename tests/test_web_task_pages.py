from __future__ import annotations

import json
import subprocess
from datetime import datetime, timedelta
from pathlib import Path

import pytest

from app.extensions import db
from app.models import Teacher
from tests.attendance_helpers import create_class, create_task


def _run_tasks_module(script: str) -> dict:
    module_url = (
        Path(__file__).resolve().parents[1]
        / "app/static/admin/tasks.js"
    ).as_uri()
    harness = """
class FakeNode {
  constructor() {
    this.children = [];
    this.dataset = {};
    this.hidden = false;
    this.disabled = false;
    this.textContent = "";
    this.value = "";
    this.listeners = new Map();
    this.classList = { toggle() {}, add() {}, remove() {} };
  }
  append(...children) {
    this.children.push(...children);
  }
  replaceChildren(...children) {
    this.children = [...children];
  }
  addEventListener(type, handler) {
    this.listeners.set(type, handler);
  }
  setAttribute() {}
  removeAttribute() {}
  getAttribute() {
    return null;
  }
  focus() {}
  querySelector() {
    return null;
  }
  querySelectorAll() {
    return [];
  }
  closest() {
    return null;
  }
}

const elements = new Map();
const element = (selector) => {
  if (!elements.has(selector)) {
    elements.set(selector, new FakeNode());
  }
  return elements.get(selector);
};
element("#task-detail-page").dataset.taskId = "1";

globalThis.document = {
  querySelector(selector) {
    if (selector === "#task-create-form") {
      return null;
    }
    return element(selector);
  },
  querySelectorAll() {
    return [];
  },
  createElement() {
    return new FakeNode();
  },
  getElementById(id) {
    return element(`#${id}`);
  },
};

globalThis.window = {
  confirm() {
    return true;
  },
  location: {
    href: "http://example.test/admin/tasks/1",
    assign() {},
    reload() {},
  },
  setTimeout(callback) {
    callback();
    return 0;
  },
};

const fetchRequests = [];
globalThis.fetch = (path, options = {}) =>
  new Promise((resolve) => {
    fetchRequests.push({ path, options, resolve });
  });

const jsonResponse = (body, status = 200) => ({
  ok: status >= 200 && status < 300,
  status,
  async json() {
    return body;
  },
});
const tick = () => new Promise((resolve) => setTimeout(resolve, 0));
const flush = async (rounds = 6) => {
  for (let index = 0; index < rounds; index += 1) {
    await tick();
  }
};

await import(__MODULE_URL__);
__SCRIPT__
"""
    harness = harness.replace("__MODULE_URL__", json.dumps(module_url))
    harness = harness.replace("__SCRIPT__", script)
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
    assert result.returncode == 0, result.stderr or result.stdout
    return json.loads(result.stdout)


def test_task_new_page_contains_required_fields(logged_in_client):
    response = logged_in_client.get("/admin/tasks/new")
    body = response.get_data(as_text=True)

    assert response.status_code == 200
    for field_id in ("class_id", "course_name", "start_at", "end_at"):
        assert f'id="{field_id}"' in body
    assert 'id="task-preview"' in body
    assert "/static/admin/tasks.js" in body


def test_tasks_root_lists_complete_teacher_owned_task_index(
    app, logged_in_client
):
    class_id = create_class(app, class_code="WEB-TASK-INDEX")
    with app.app_context():
        teacher_id = db.session.execute(db.select(Teacher)).scalar_one().id
        other = Teacher(username="web-index-other", password_hash="not-used")
        db.session.add(other)
        db.session.commit()
        other_id = other.id
    other_class_id = create_class(
        app,
        class_code="WEB-TASK-INDEX-OTHER",
        teacher_id=other_id,
    )
    task_ids = []
    start = datetime(2026, 11, 1, 1, 0)
    for index in range(8):
        task_id, _ = create_task(
            app,
            class_id=class_id,
            teacher_id=teacher_id,
            course_name=f"完整任务 {index + 1}",
            start_at=start + timedelta(days=index),
        )
        task_ids.append(task_id)
    other_task_id, _ = create_task(
        app,
        class_id=other_class_id,
        teacher_id=other_id,
        course_name="其他教师任务",
    )

    response = logged_in_client.get("/admin/tasks")
    body = response.get_data(as_text=True)

    assert response.status_code == 200
    assert 'id="task-index"' in body
    assert 'href="/admin/tasks/new"' in body
    for index, task_id in enumerate(task_ids, start=1):
        assert f"完整任务 {index}" in body
        assert f'href="/admin/tasks/{task_id}"' in body
    assert other_task_id and "其他教师任务" not in body


def test_dashboard_links_to_task_detail_and_task_creation(
    app, logged_in_client
):
    class_id = create_class(app, class_code="WEB-DASH-TASK-LINK")
    task_id, _ = create_task(app, class_id=class_id)

    response = logged_in_client.get("/admin")
    body = response.get_data(as_text=True)

    assert response.status_code == 200
    assert f'href="/admin/tasks/{task_id}"' in body
    assert 'href="/admin/tasks/new"' in body


def test_task_detail_and_correction_dialog_render(app, logged_in_client):
    class_id = create_class(app, class_code="WEB-DETAIL")
    task_id, public_id = create_task(app, class_id=class_id)

    response = logged_in_client.get(f"/admin/tasks/{task_id}")
    body = response.get_data(as_text=True)

    assert response.status_code == 200
    assert 'id="attendance-results"' in body
    assert 'id="correction-dialog"' in body
    assert "导出 Excel" in body
    assert "相似度" in body
    assert "最近识别证据" in body
    assert f'data-task-id="{task_id}"' in body
    assert public_id in body
    assert "/static/admin/tasks.js" in body


def test_qr_route_returns_svg_for_owned_task(app, logged_in_client):
    class_id = create_class(app, class_code="WEB-QR")
    task_id, _ = create_task(app, class_id=class_id)

    response = logged_in_client.get(f"/admin/tasks/{task_id}/qrcode")

    assert response.status_code == 200
    assert response.mimetype == "image/svg+xml"
    assert b"<svg" in response.data


@pytest.mark.parametrize(
    "path",
    [
        "/admin/tasks",
        "/admin/tasks/new",
        "/admin/tasks/1",
        "/admin/tasks/1/qrcode",
    ],
)
def test_task_pages_redirect_anonymous_users(client, path):
    response = client.get(path)

    assert response.status_code == 302
    assert response.headers["Location"] == "/admin/login"


@pytest.mark.parametrize("path_suffix", ["", "/qrcode"])
def test_task_pages_reject_task_owned_by_another_teacher(
    app, logged_in_client, path_suffix
):
    with app.app_context():
        other = Teacher(username="web-task-other", password_hash="not-used")
        db.session.add(other)
        db.session.commit()
        other_id = other.id
    class_id = create_class(
        app, class_code="WEB-TASK-OTHER", teacher_id=other_id
    )
    task_id, _ = create_task(
        app, class_id=class_id, teacher_id=other_id
    )

    response = logged_in_client.get(
        f"/admin/tasks/{task_id}{path_suffix}"
    )

    assert response.status_code == 404


def test_task_module_uses_existing_task_apis_and_safe_result_fields(client):
    response = client.get("/static/admin/tasks.js")
    body = response.get_data(as_text=True)

    assert response.status_code == 200
    for fragment in (
        '"/api/v1/tasks"',
        "/attendance",
        "/students/${studentId}/adjust",
        "/end",
        "/cancel",
        "/export",
        "target_status",
        "reason",
        "task-loading",
        "task-empty",
        "task-error",
    ):
        assert fragment in body
    for forbidden in (
        "encrypted_blob",
        "embedding",
        "threshold",
        "image contents",
    ):
        assert forbidden not in body.lower()


def test_task_detail_exposes_only_supported_correction_statuses(
    app, logged_in_client
):
    class_id = create_class(app, class_code="WEB-CORRECTION-STATUSES")
    task_id, _ = create_task(app, class_id=class_id)

    body = logged_in_client.get(
        f"/admin/tasks/{task_id}"
    ).get_data(as_text=True)

    for status in ("present", "absent", "excused", "revoked"):
        assert f'value="{status}"' in body
    assert 'maxlength="120"' in body
    assert 'id="lifecycle-dialog"' in body
    assert "结束任务" in body
    assert "取消任务" in body


def test_correction_success_message_requires_result_reload(client):
    response = client.get("/static/admin/tasks.js")
    body = response.get_data(as_text=True)
    correction_handler = body.split(
        "correctionForm?.addEventListener", maxsplit=1
    )[1].split("function openLifecycleDialog", maxsplit=1)[0]

    assert response.status_code == 200
    assert "const reloaded = await loadResults();" in correction_handler
    assert "if (reloaded) {" in correction_handler
    assert (
        correction_handler.index("if (reloaded) {")
        < correction_handler.index("setActionMessage")
    )
    assert "await loadResults();\n      setActionMessage" not in (
        correction_handler
    )


def test_task_detail_renders_teacher_recognition_evidence_as_text():
    result = _run_tasks_module(
        """
fetchRequests[0].resolve(
  jsonResponse({
    code: 0,
    data: {
      task: { state: "closed" },
      summary: {
        present: 0,
        absent: 0,
        excused: 0,
        revoked: 0,
      },
      rows: [
        {
          student_id: 7,
          student_no: "FACE-7",
          name: "识别学生",
          status: "recognition_failed",
          source: null,
          checked_at: null,
          similarity: 0.42,
          last_attempt_at: "2026-11-29T01:00:00Z",
          last_error_code: 30005,
          last_request_id: "recognition-request-01",
          adjustment: null,
        },
      ],
    },
  }),
);
await flush(8);

const row = element("#attendance-results-body").children[0];
const text = (node) =>
  `${node.textContent}${node.children.map((child) => text(child)).join("")}`;
console.log(
  JSON.stringify({
    cells: row.children.map((cell) => text(cell)),
  }),
);
"""
    )

    assert result["cells"] == [
        "识别学生学号 FACE-7",
        "识别失败",
        "--",
        "最近尝试 2026-11-29 09:00",
        "42.0%",
        "错误码 30005 · 请求 ID recognition-request-01",
        "--",
        "更正",
    ]


def test_task_detail_uses_placeholder_for_missing_recognition_evidence():
    result = _run_tasks_module(
        """
fetchRequests[0].resolve(
  jsonResponse({
    code: 0,
    data: {
      task: { state: "closed" },
      summary: { present: 1, absent: 0, excused: 0, revoked: 0 },
      rows: [
        {
          student_id: 8,
          student_no: "NO-EVIDENCE-8",
          name: "无证据学生",
          status: "absent",
          source: null,
          checked_at: null,
          similarity: null,
          last_attempt_at: null,
          last_error_code: null,
          last_request_id: null,
          adjustment: null,
        },
      ],
    },
  }),
);
await flush(8);

const row = element("#attendance-results-body").children[0];
console.log(
  JSON.stringify({
    time: row.children[3].textContent,
    similarity: row.children[4].textContent,
    evidence: row.children[5].textContent,
  }),
);
"""
    )

    assert result == {
        "time": "--",
        "similarity": "--",
        "evidence": "--",
    }
