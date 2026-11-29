from __future__ import annotations

import json
import re
import subprocess
from datetime import datetime, timedelta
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


def _run_classes_interaction_module(script: str) -> dict:
    module_url = (
        Path(__file__).resolve().parents[1]
        / "app/static/admin/classes.js"
    ).as_uri()
    harness = """
class FakeNode {
  constructor() {
    this.children = [];
    this.dataset = {};
    this.hidden = false;
    this.disabled = false;
    this.open = false;
    this.content = "";
    this.textContent = "";
    this.value = "";
    this.parent = null;
    this.listeners = new Map();
    this.attributes = new Map();
    this.classList = {
      toggle() {},
      add() {},
      remove() {},
    };
  }
  append(...children) {
    for (const child of children) {
      child.parent = this;
      this.children.push(child);
    }
  }
  replaceChildren(...children) {
    this.children = [];
    this.append(...children);
  }
  addEventListener(type, handler) {
    if (!this.listeners.has(type)) {
      this.listeners.set(type, []);
    }
    this.listeners.get(type).push(handler);
  }
  dispatch(type, event) {
    for (const handler of this.listeners.get(type) || []) {
      handler(event);
    }
  }
  setAttribute(name, value) {
    this.attributes.set(name, String(value));
  }
  removeAttribute(name) {
    this.attributes.delete(name);
  }
  showModal() {
    this.open = true;
  }
  close() {
    this.open = false;
  }
  focus() {}
  querySelector(selector) {
    return this.querySelectorAll(selector)[0] || null;
  }
  querySelectorAll(selector) {
    const matches = [];
    const visit = (node) => {
      for (const child of node.children) {
        if (matchesSelector(child, selector)) {
          matches.push(child);
        }
        visit(child);
      }
    };
    visit(this);
    return matches;
  }
  closest(selector) {
    let node = this;
    while (node) {
      if (matchesSelector(node, selector)) {
        return node;
      }
      node = node.parent;
    }
    return null;
  }
}

function matchesSelector(node, selector) {
  if (selector.startsWith("#")) {
    return node.id === selector.slice(1);
  }
  if (selector === "dialog") {
    return node.tagName === "dialog";
  }
  if (selector === "button") {
    return node.tagName === "button";
  }
  if (selector === "[data-t04-action]") {
    return node.dataset.t04Action !== undefined;
  }
  if (selector === "[data-roster-action]") {
    return node.dataset.rosterAction !== undefined;
  }
  return false;
}

const elements = new Map();
const element = (selector) => {
  if (!elements.has(selector)) {
    const node = new FakeNode();
    node.id = selector.startsWith("#") ? selector.slice(1) : "";
    elements.set(selector, node);
  }
  return elements.get(selector);
};

const classesPage = element("#classes-page");
classesPage.dataset.selectedClassId = "";

globalThis.document = {
  querySelector(selector) {
    return element(selector);
  },
  querySelectorAll() {
    return [];
  },
  createElement(tagName) {
    const node = new FakeNode();
    node.tagName = tagName;
    return node;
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
    href: "http://example.test/admin/classes",
    assign() {},
  },
  history: {
    replaceState() {},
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
const actionButton = (action, label) => {
  const node = new FakeNode();
  node.tagName = "button";
  node.dataset.t04Action = action;
  node.textContent = label;
  return node;
};

const classesModule = await import(__MODULE_URL__);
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
    assert "近 7 天任务" in body
    assert "本周任务" not in body
    assert 'id="dashboard-metrics"' in body
    assert 'id="recent-tasks"' in body
    assert "/static/admin/dashboard.js" in body


def test_dashboard_formats_recent_task_time_in_shanghai(
    app, logged_in_client
):
    teacher_id = _teacher_id(app)
    class_id = create_class(app, class_code="WEB-DASH-TIME")
    with app.app_context():
        db.session.add(
            AttendanceTask(
                public_id="web-dashboard-known-utc",
                class_id=class_id,
                teacher_id=teacher_id,
                course_name="时区回归课程",
                start_at=datetime(2026, 11, 29, 1, 0),
                end_at=datetime(2026, 11, 29, 2, 0),
            )
        )
        db.session.commit()

    response = logged_in_client.get("/admin")
    body = response.get_data(as_text=True)

    assert response.status_code == 200
    assert "11-29 09:00" in body
    assert "11-29 01:00" not in body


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
    class_id = create_class(app, class_code="WEB-IMPORT", name="导入班")

    response = logged_in_client.get(
        f"/admin/classes/import?class_id={class_id}"
    )
    body = response.get_data(as_text=True)

    assert response.status_code == 200
    assert 'id="roster-import-form"' in body
    assert 'id="import-result"' in body
    assert 'enctype="multipart/form-data"' in body
    assert "导入班" in body
    assert re.search(
        rf'value="{class_id}"\s+selected',
        body,
    )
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


def test_t04_drawer_formats_timeline_times_in_shanghai():
    result = _run_classes_module(
        """
classesModule.renderDrawer({
  student_id: 7,
  student_no: "DETAIL-7",
  name: "时间线学生",
  classes: [],
  binding: { bound: true },
  consent: { granted: true },
  templates: [],
  timeline: [
    {
      event_type: "privacy.consent_granted",
      result: "success",
      created_at: "2026-11-29T01:00:00Z",
    },
  ],
});
const item = elements.get("#t04-timeline").children[0];
console.log(
  JSON.stringify({
    meta: item.children[0].children[1].textContent,
  }),
);
"""
    )

    assert "09:00" in result["meta"]
    assert "01:00" not in result["meta"]


def test_t03_token_expiry_formats_in_shanghai():
    result = _run_classes_interaction_module(
        """
fetchRequests[0].resolve(jsonResponse({ code: 0, data: [] }));
await flush();
const rosterPromise = classesModule.loadRoster(1);
fetchRequests.at(-1).resolve(
  jsonResponse({
    code: 0,
    data: [
      {
        student_id: 7,
        student_no: "TOKEN-7",
        name: "令牌学生",
        bound: true,
        consent_granted: true,
        template_status: "active",
        active_template_count: 1,
      },
    ],
  }),
);
await rosterPromise;

const tokenTrigger = new FakeNode();
tokenTrigger.dataset.rosterAction = "token";
tokenTrigger.dataset.studentId = "7";
element("#roster-body").dispatch("click", { target: tokenTrigger });
await flush(1);
fetchRequests.at(-1).resolve(
  jsonResponse({
    code: 0,
    data: {
      token: "one-time-token",
      expires_at: "2026-11-29T01:00:00Z",
    },
  }),
);
await flush(4);

console.log(
  JSON.stringify({
    expiry: element("#token-expiry").textContent,
  }),
);
"""
    )

    assert "09:00" in result["expiry"]
    assert "01:00" not in result["expiry"]


def test_t04_drawer_displays_request_ids_for_detail_and_lifecycle_errors():
    result = _run_classes_interaction_module(
        """
fetchRequests[0].resolve(jsonResponse({ code: 0, data: [] }));
await flush();

const rosterPromise = classesModule.loadRoster(1);
fetchRequests.at(-1).resolve(
  jsonResponse({
    code: 0,
    data: [
      {
        student_id: 7,
        student_no: "DETAIL-7",
        name: "请求编号学生",
        bound: true,
        consent_granted: true,
        template_status: "active",
        active_template_count: 1,
      },
    ],
  }),
);
await rosterPromise;

const rosterBody = element("#roster-body");
const detailTrigger = new FakeNode();
detailTrigger.dataset.rosterAction = "detail";
detailTrigger.dataset.studentId = "7";
rosterBody.dispatch("click", { target: detailTrigger });

fetchRequests.at(-1).resolve(
  jsonResponse(
    {
      code: 50001,
      message: "详情读取失败",
      request_id: "detail-request-01",
    },
    500,
  ),
);
await flush();
const detailError = element("#t04-error").textContent;

rosterBody.dispatch("click", { target: detailTrigger });
fetchRequests.at(-1).resolve(
  jsonResponse({
    code: 0,
    data: {
      student_id: 7,
      student_no: "DETAIL-7",
      name: "请求编号学生",
      binding: { bound: true },
      consent: { granted: true },
      classes: [],
      templates: [],
      timeline: [],
    },
  }),
);
await flush();

const drawer = element("#student-detail-drawer");
const unbind = actionButton("unbind", "解除绑定");
drawer.append(unbind);
element("#t04-reason").value = "身份信息需要复核";
drawer.dispatch("click", { target: unbind });

const lifecycleRequest = fetchRequests.at(-1);
lifecycleRequest.resolve(
  jsonResponse(
    {
      code: 50002,
      message: "解除绑定失败",
      request_id: "lifecycle-request-01",
    },
    500,
  ),
);
await flush();

console.log(
  JSON.stringify({
    detailError,
    actionMessage: element("#t04-action-message").textContent,
    lifecyclePath: lifecycleRequest.path,
  }),
);
"""
    )

    assert result["detailError"] == "详情读取失败\n请求编号：detail-request-01"
    assert result["actionMessage"] == (
        "解除绑定失败\n请求编号：lifecycle-request-01"
    )
    assert result["lifecyclePath"] == (
        "/api/v1/classes/1/students/7/unbind"
    )


def test_t04_lifecycle_actions_lock_as_a_group_until_refresh_finishes():
    result = _run_classes_interaction_module(
        """
fetchRequests[0].resolve(jsonResponse({ code: 0, data: [] }));
await flush();

const rosterRows = [
  {
    student_id: 7,
    student_no: "DETAIL-7",
    name: "并发学生",
    bound: true,
    consent_granted: true,
    template_status: "active",
    active_template_count: 1,
  },
];
const rosterPromise = classesModule.loadRoster(1);
fetchRequests.at(-1).resolve(jsonResponse({ code: 0, data: rosterRows }));
await rosterPromise;

const rosterBody = element("#roster-body");
const detailTrigger = new FakeNode();
detailTrigger.dataset.rosterAction = "detail";
detailTrigger.dataset.studentId = "7";

const drawer = element("#student-detail-drawer");
const drawerContent = element("#t04-content");
drawer.append(drawerContent);
drawerContent.append(
  element("#t04-templates"),
  element("#t04-timeline"),
  element("#t04-action-message"),
);
rosterBody.dispatch("click", { target: detailTrigger });

const detail = {
  student_id: 7,
  student_no: "DETAIL-7",
  name: "并发学生",
  binding: { bound: true },
  consent: { granted: true },
  classes: [],
  templates: [
    {
      id: 11,
      status: "active",
      model_version: "mock-v1",
    },
  ],
  timeline: [],
};
fetchRequests.at(-1).resolve(jsonResponse({ code: 0, data: detail }));
await flush();

const unbind = actionButton("unbind", "解除绑定");
const reEnrollment = actionButton("re-enrollment", "重新采集");
const alreadyDisabled = actionButton("activate", "原已禁用");
alreadyDisabled.disabled = true;
drawer.append(unbind, reEnrollment, alreadyDisabled);
element("#t04-reason").value = "身份信息需要复核";

drawer.dispatch("click", { target: unbind });
await flush(2);
const firstLifecycleRequest = fetchRequests.at(-1);
const actionRequests = () =>
  fetchRequests.filter(
    (request) =>
      request.options.method === "POST" &&
      request.path.includes("/students/7/"),
  );

const pendingControls = drawer.querySelectorAll("[data-t04-action]");
if (
  actionRequests().length !== 1 ||
  pendingControls.some((control) => !control.disabled)
) {
  throw new Error(
    `Expected one locked lifecycle request, received ${JSON.stringify({
      requests: actionRequests().map((request) => request.path),
      controls: pendingControls.map((control) => ({
        label: control.textContent,
        disabled: control.disabled,
      })),
    })}`,
  );
}

drawer.dispatch("click", { target: reEnrollment });
await flush(2);
if (actionRequests().length !== 1) {
  throw new Error(
    `A second lifecycle action fired while the first was pending: ${JSON.stringify(
      actionRequests().map((request) => request.path),
    )}`,
  );
}

firstLifecycleRequest.resolve(
  jsonResponse({ code: 0, data: { student_id: 7 } }),
);
await flush(2);
const rosterReload = fetchRequests.at(-1);
if (!rosterReload.path.endsWith("/api/v1/classes/1/roster")) {
  throw new Error(`Expected roster reload, received ${rosterReload.path}`);
}
if (
  drawer
    .querySelectorAll("[data-t04-action]")
    .some((control) => !control.disabled)
) {
  throw new Error("Lifecycle controls unlocked before the roster reload finished");
}

rosterReload.resolve(jsonResponse({ code: 0, data: rosterRows }));
await flush(2);
const detailRefresh = fetchRequests.at(-1);
if (!detailRefresh.path.endsWith("/api/v1/classes/1/students/7")) {
  throw new Error(`Expected detail refresh, received ${detailRefresh.path}`);
}
if (
  drawer
    .querySelectorAll("[data-t04-action]")
    .some((control) => !control.disabled)
) {
  throw new Error("Lifecycle controls unlocked before the detail refresh finished");
}

detailRefresh.resolve(
  jsonResponse({
    code: 0,
    data: {
      ...detail,
      templates: [
        {
          id: 12,
          status: "inactive",
          model_version: "mock-v1",
        },
      ],
    },
  }),
);
await flush(8);

const finalControls = drawer
  .querySelectorAll("[data-t04-action]")
  .map((control) => ({
    label: control.textContent,
    disabled: control.disabled,
  }));
console.log(
  JSON.stringify({
    requestCount: actionRequests().length,
    finalControls,
    actionMessage: element("#t04-action-message").textContent,
  }),
);
"""
    )

    assert result["requestCount"] == 1
    assert result["actionMessage"] == "操作已保存，状态已同步。"
    assert {item["label"] for item in result["finalControls"]} == {
        "解除绑定",
        "重新采集",
        "原已禁用",
        "启用",
    }
    assert {
        item["label"]
        for item in result["finalControls"]
        if item["disabled"]
    } == {"原已禁用"}


def test_t04_out_of_order_detail_keeps_display_and_action_target_on_latest_student():
    result = _run_classes_interaction_module(
        """
fetchRequests[0].resolve(jsonResponse({ code: 0, data: [] }));
await flush();

const rosterRows = [
  {
    student_id: 7,
    student_no: "A-7",
    name: "学生甲",
    bound: true,
    consent_granted: true,
    template_status: "active",
    active_template_count: 1,
  },
  {
    student_id: 8,
    student_no: "B-8",
    name: "学生乙",
    bound: true,
    consent_granted: true,
    template_status: "active",
    active_template_count: 1,
  },
];
const rosterPromise = classesModule.loadRoster(1);
fetchRequests.at(-1).resolve(jsonResponse({ code: 0, data: rosterRows }));
await rosterPromise;

const rosterBody = element("#roster-body");
const detailA = new FakeNode();
detailA.dataset.rosterAction = "detail";
detailA.dataset.studentId = "7";
rosterBody.dispatch("click", { target: detailA });
await flush(1);
const detailRequestA = fetchRequests.at(-1);

const detailB = new FakeNode();
detailB.dataset.rosterAction = "detail";
detailB.dataset.studentId = "8";
rosterBody.dispatch("click", { target: detailB });
await flush(1);
const detailRequestB = fetchRequests.at(-1);

detailRequestB.resolve(
  jsonResponse({
    code: 0,
    data: {
      student_id: 8,
      student_no: "B-8",
      name: "学生乙",
      binding: { bound: true },
      consent: { granted: true },
      classes: [],
      templates: [],
      timeline: [],
    },
  }),
);
await flush(4);

detailRequestA.resolve(
  jsonResponse({
    code: 0,
    data: {
      student_id: 7,
      student_no: "A-7",
      name: "学生甲",
      binding: { bound: true },
      consent: { granted: true },
      classes: [],
      templates: [],
      timeline: [],
    },
  }),
);
await flush(4);

const drawer = element("#student-detail-drawer");
const unbind = actionButton("unbind", "解除绑定");
drawer.append(unbind);
element("#t04-reason").value = "复核当前显示的学生";
drawer.dispatch("click", { target: unbind });
await flush(2);
const lifecycleRequest = fetchRequests.at(-1);

console.log(
  JSON.stringify({
    subtitle: element("#student-detail-subtitle").textContent,
    lifecyclePath: lifecycleRequest.path,
  }),
);
"""
    )

    assert result == {
        "subtitle": "学生乙 · B-8",
        "lifecyclePath": "/api/v1/classes/1/students/8/unbind",
    }


def test_classes_import_link_tracks_client_side_class_selection():
    result = _run_classes_interaction_module(
        """
fetchRequests[0].resolve(
  jsonResponse({
    code: 0,
    data: [
      { id: 1, name: "一班", class_code: "A", is_active: true },
      { id: 2, name: "二班", class_code: "B", is_active: true },
    ],
  }),
);
await flush();
const initialRoster = fetchRequests.at(-1);
initialRoster.resolve(jsonResponse({ code: 0, data: [] }));
await flush();

const importLink = element("#classes-import-link");
importLink.href = "/admin/classes/import?class_id=1";
const selector = element("#class-selector");
selector.value = "2";
selector.dispatch("change", { target: selector });
await flush(1);
const selectedRoster = fetchRequests.at(-1);
selectedRoster.resolve(jsonResponse({ code: 0, data: [] }));
await flush(4);

console.log(JSON.stringify({ href: importLink.href }));
"""
    )

    assert result["href"].endswith(
        "/admin/classes/import?class_id=2"
    )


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
