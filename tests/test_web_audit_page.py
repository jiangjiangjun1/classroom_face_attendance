from __future__ import annotations

import json
import shutil
import subprocess
import textwrap
from datetime import datetime
from pathlib import Path

import pytest

from app.extensions import db
from app.models import AttendanceTask, AuditLog, ClassGroup, Teacher
from app.security import hash_password


def _teacher_id(app, username: str = "teacher") -> int:
    with app.app_context():
        return db.session.execute(
            db.select(Teacher.id).filter_by(username=username)
        ).scalar_one()


def _add_audit(
    app,
    *,
    teacher_id: int,
    event_type: str,
    detail: dict,
    created_at: datetime,
    actor_id: str | None = None,
    resource_type: str = "privacy_request",
    resource_id: str = "42",
) -> int:
    with app.app_context():
        audit = AuditLog(
            event_type=event_type,
            actor_type="teacher",
            actor_id=actor_id or str(teacher_id),
            resource_type=resource_type,
            resource_id=resource_id,
            result="success",
            request_id=f"audit-filter-{event_type}",
            detail_json=json.dumps(detail),
            created_at=created_at,
        )
        db.session.add(audit)
        db.session.commit()
        return audit.id


def test_audit_filters_are_teacher_scoped(app, logged_in_client):
    owner_id = _teacher_id(app)
    with app.app_context():
        other = Teacher(
            username="audit-filter-other",
            password_hash=hash_password("test-password-123"),
            must_change_password=False,
        )
        db.session.add(other)
        db.session.commit()
        other_id = other.id

    matching_id = _add_audit(
        app,
        teacher_id=owner_id,
        event_type="privacy.requested",
        detail={"reason": "privacy deletion request"},
        created_at=datetime(2026, 6, 1, 8, 30),
    )
    outside_range_id = _add_audit(
        app,
        teacher_id=owner_id,
        event_type="privacy.completed",
        detail={"reason": "privacy deletion complete"},
        created_at=datetime(2027, 1, 1, 0, 0),
    )
    wrong_query_id = _add_audit(
        app,
        teacher_id=owner_id,
        event_type="attendance.exported",
        detail={"course": "software engineering"},
        created_at=datetime(2026, 6, 2, 8, 30),
        resource_type="attendance_task",
    )
    other_teacher_id = _add_audit(
        app,
        teacher_id=other_id,
        event_type="privacy.requested",
        detail={"reason": "privacy deletion request"},
        created_at=datetime(2026, 6, 3, 8, 30),
    )

    response = logged_in_client.get(
        "/api/v1/audit"
        f"?q=privacy&actor_id={owner_id}"
        "&start_at=2026-01-01T00:00:00Z"
        "&end_at=2026-12-31T23:59:59Z"
    )

    assert response.status_code == 200
    identifiers = {item["id"] for item in response.get_json()["data"]}
    assert identifiers == {matching_id}
    assert outside_range_id not in identifiers
    assert wrong_query_id not in identifiers
    assert other_teacher_id not in identifiers


def test_audit_actor_filter_excludes_visible_other_actor(app, logged_in_client):
    owner_id = _teacher_id(app)
    with app.app_context():
        other = Teacher(
            username="audit-actor-other",
            password_hash=hash_password("test-password-123"),
            must_change_password=False,
        )
        db.session.add(other)
        db.session.flush()
        class_group = ClassGroup(
            class_code="audit-actor-class",
            name="审计筛选测试班",
            teacher_id=owner_id,
        )
        db.session.add(class_group)
        db.session.flush()
        task = AttendanceTask(
            public_id="audit-actor-task",
            class_id=class_group.id,
            teacher_id=owner_id,
            course_name="审计筛选测试",
            start_at=datetime(2026, 6, 1, 8, 0),
            end_at=datetime(2026, 6, 1, 9, 0),
        )
        db.session.add(task)
        db.session.commit()
        other_id = other.id
        task_id = task.id

    matching_id = _add_audit(
        app,
        teacher_id=owner_id,
        event_type="privacy.requested",
        detail={"reason": "privacy deletion request"},
        created_at=datetime(2026, 6, 1, 8, 30),
    )
    visible_other_actor_id = _add_audit(
        app,
        teacher_id=owner_id,
        actor_id=str(other_id),
        event_type="privacy.requested",
        detail={"reason": "privacy deletion request"},
        created_at=datetime(2026, 6, 1, 8, 30),
        resource_type="attendance_task",
        resource_id=str(task_id),
    )

    response = logged_in_client.get(
        f"/api/v1/audit?q=privacy&actor_id={owner_id}"
    )

    assert response.status_code == 200
    identifiers = {item["id"] for item in response.get_json()["data"]}
    assert identifiers == {matching_id}
    assert visible_other_actor_id not in identifiers


def test_audit_start_filter_excludes_earlier_visible_row(app, logged_in_client):
    owner_id = _teacher_id(app)
    matching_id = _add_audit(
        app,
        teacher_id=owner_id,
        event_type="privacy.requested",
        detail={"reason": "privacy deletion request"},
        created_at=datetime(2026, 6, 1, 8, 30),
    )
    before_start_id = _add_audit(
        app,
        teacher_id=owner_id,
        event_type="privacy.requested",
        detail={"reason": "privacy deletion request"},
        created_at=datetime(2025, 12, 31, 23, 59),
    )

    response = logged_in_client.get(
        f"/api/v1/audit?q=privacy&actor_id={owner_id}"
        "&start_at=2026-01-01T00:00:00Z"
    )

    assert response.status_code == 200
    identifiers = {item["id"] for item in response.get_json()["data"]}
    assert identifiers == {matching_id}
    assert before_start_id not in identifiers


@pytest.mark.parametrize(
    "query",
    [
        "start_at=not-a-date",
        "start_at=2026-01-01T00:00:00",
        "start_at=0001-01-01T00:00:00%2B14:00",
        "end_at=not-a-date",
        "end_at=2026-12-31T23:59:59",
    ],
)
def test_audit_rejects_invalid_or_naive_filter_dates(
    app, logged_in_client, query
):
    app.config["PROPAGATE_EXCEPTIONS"] = False
    response = logged_in_client.get(f"/api/v1/audit?{query}")

    assert response.status_code == 400
    assert response.get_json()["code"] == 10001


def test_audit_rejects_start_later_than_end(logged_in_client):
    response = logged_in_client.get(
        "/api/v1/audit"
        "?start_at=2026-12-31T23:59:59Z"
        "&end_at=2026-01-01T00:00:00Z"
    )

    assert response.status_code == 400
    assert response.get_json()["code"] == 10001


def test_audit_page_renders_filters_and_privacy_table(logged_in_client):
    response = logged_in_client.get("/admin/audit")
    body = response.get_data(as_text=True)

    assert response.status_code == 200
    assert 'id="audit-filter-form"' in body
    assert 'id="audit-table"' in body
    assert 'id="privacy-request-table"' in body
    assert "原图" in body
    assert "/static/admin/audit.js" in body
    for field_id in (
        "audit-query",
        "audit-event-type",
        "audit-start-at",
        "audit-end-at",
        "audit-actor-id",
    ):
        assert f'id="{field_id}"' in body
    for state_id in (
        "audit-loading",
        "audit-empty",
        "audit-error",
        "privacy-loading",
        "privacy-empty",
        "privacy-error",
    ):
        assert f'id="{state_id}"' in body
    assert "导出" not in body


def test_audit_page_redirects_anonymous_users(client):
    response = client.get("/admin/audit")

    assert response.status_code == 302
    assert response.headers["Location"] == "/admin/login"


def test_audit_module_loads_both_sources_and_applies_server_filters(client):
    response = client.get("/static/admin/audit.js")
    body = response.get_data(as_text=True)

    assert response.status_code == 200
    for fragment in (
        '"/api/v1/audit"',
        '"/api/v1/privacy/requests"',
        "Promise.all",
        "URLSearchParams",
        "start_at",
        "end_at",
        "actor_id",
        "event_type",
        "audit-loading",
        "audit-empty",
        "audit-error",
        "privacy-loading",
        "privacy-empty",
        "privacy-error",
        "textContent",
        "已脱敏",
        "原图",
    ):
        assert fragment in body
    assert "/export" not in body
    assert "audit-export" not in body


def test_audit_module_renders_text_status_labels(client):
    body = client.get("/static/admin/audit.js").get_data(as_text=True)

    for label in (
        "成功",
        "失败",
        "已拒绝",
        "待处理",
        "已完成",
        "删除",
    ):
        assert label in body


AUDIT_JS_HARNESS = r"""
import { pathToFileURL } from "node:url";

const modulePath = process.argv[2];
const scenario = process.argv[3];
const elements = new Map();

class FakeElement {
  constructor(kind = "element") {
    this.kind = kind;
    this.value = "";
    this.hidden = false;
    this.disabled = false;
    this.textContent = "";
    this.className = "";
    this.title = "";
    this.dataset = {};
    this.children = [];
    this.listeners = new Map();
    this.queryMap = new Map();
    this.attributes = new Map();
  }

  addEventListener(type, handler) {
    this.listeners.set(type, handler);
  }

  append(...nodes) {
    for (const node of nodes) {
      if (node?.kind === "fragment") {
        this.children.push(...node.children);
      } else {
        this.children.push(node);
      }
    }
  }

  replaceChildren(...nodes) {
    this.children = [];
    this.append(...nodes);
  }

  querySelector(selector) {
    return this.queryMap.get(selector) || null;
  }

  setAttribute(name, value) {
    this.attributes.set(name, String(value));
  }

  removeAttribute(name) {
    this.attributes.delete(name);
  }
}

function element(selector) {
  if (!elements.has(selector)) {
    elements.set(selector, new FakeElement());
  }
  return elements.get(selector);
}

const errorRegion = element("#error-region");
errorRegion.queryMap.set("[data-error-message]", element("#error-message"));
errorRegion.queryMap.set("#error-request-id", element("#error-request-id-value"));
errorRegion.hidden = true;

globalThis.document = {
  querySelector(selector) {
    return element(selector);
  },
  createElement() {
    return new FakeElement();
  },
  createDocumentFragment() {
    return new FakeElement("fragment");
  },
};
globalThis.window = {
  setTimeout(callback) {
    callback();
    return 0;
  },
};
globalThis.Option = class FakeOption {
  constructor(text, value) {
    this.text = text;
    this.value = value;
  }
};
globalThis.__auditRequests = [];

const tick = () => new Promise((resolve) => setTimeout(resolve, 0));
const flush = async (rounds = 4) => {
  for (let index = 0; index < rounds; index += 1) {
    await tick();
  }
};

function responseFor(data) {
  return {
    response: { ok: true },
    body: { code: 0, data },
  };
}

function errorFor(message) {
  return {
    response: { ok: false },
    body: { code: 50002, message, request_id: "old-request" },
  };
}

function textOf(node) {
  return `${node.textContent || ""}${node.children.map(textOf).join("")}`;
}

function assertRenderedAudit(expectedText, excludedText, expectedCount) {
  const rendered = textOf(element("#audit-table-body"));
  const count = element("#audit-row-count").textContent;
  if (!rendered.includes(expectedText)) {
    throw new Error(
      `Expected rendered audit body to include ${expectedText}: ${JSON.stringify({
        rendered,
        count,
        auditError: element("#audit-error").textContent,
        globalError: element("#error-message").textContent,
        requests: globalThis.__auditRequests.map((request) => request.path),
      })}`
    );
  }
  if (excludedText && rendered.includes(excludedText)) {
    throw new Error(`Expected rendered audit body to exclude ${excludedText}`);
  }
  if (count !== expectedCount) {
    throw new Error(`Expected audit count ${expectedCount}, received ${count}`);
  }
}

await import(pathToFileURL(modulePath).href);
await flush(2);

const auditRequest = (index) =>
  globalThis.__auditRequests.filter((request) =>
    request.path.startsWith("/api/v1/audit")
  )[index];
const privacyRequest = () =>
  globalThis.__auditRequests.find((request) =>
    request.path.startsWith("/api/v1/privacy/requests")
  );

if (scenario === "out-of-order") {
  const oldRows = [
    {
      event_type: "old-event-one",
      actor_type: "teacher",
      actor_id: "1",
      resource_type: "attendance_task",
      resource_id: "1",
      result: "success",
      request_id: "old-1",
      detail: {},
      created_at: "2026-01-01T00:00:00Z",
    },
    {
      event_type: "old-event-two",
      actor_type: "teacher",
      actor_id: "1",
      resource_type: "attendance_task",
      resource_id: "1",
      result: "success",
      request_id: "old-2",
      detail: {},
      created_at: "2026-01-01T00:00:00Z",
    },
  ];
  const newRows = [
    {
      event_type: "new-event",
      actor_type: "teacher",
      actor_id: "1",
      resource_type: "attendance_task",
      resource_id: "1",
      result: "success",
      request_id: "new-1",
      detail: {},
      created_at: "2026-01-01T00:00:00Z",
    },
  ];

  element("#audit-query").value = "new";
  const form = element("#audit-filter-form");
  form.listeners.get("submit")({ preventDefault() {} });
  await flush(1);
  const newerRequest = auditRequest(1);
  if (!newerRequest?.path.includes("q=new")) {
    throw new Error(`Expected filtered audit request, received ${newerRequest?.path}`);
  }

  newerRequest.resolve(responseFor(newRows));
  await flush();
  assertRenderedAudit("new-event", "old-event", "1");

  auditRequest(0).resolve(responseFor(oldRows));
  privacyRequest().resolve(responseFor([]));
  await flush();
  assertRenderedAudit("new-event", "old-event", "1");
} else if (scenario === "error-retry") {
  auditRequest(0).resolve(errorFor("第一次加载失败"));
  privacyRequest().resolve(responseFor([]));
  await flush();
  if (errorRegion.hidden) {
    throw new Error("Expected the initial request failure to show the global error");
  }

  const form = element("#audit-filter-form");
  form.listeners.get("submit")({ preventDefault() {} });
  await flush(1);
  auditRequest(1).resolve(responseFor([]));
  await flush();
  if (!errorRegion.hidden) {
    throw new Error("Expected a successful retry to clear the global error");
  }
} else {
  throw new Error(`Unknown scenario: ${scenario}`);
}
"""


def _run_audit_module_scenario(tmp_path: Path, scenario: str) -> None:
    repository = Path(__file__).resolve().parents[1]
    module_dir = tmp_path / "audit-module"
    module_dir.mkdir()
    shutil.copyfile(
        repository / "app/static/admin/audit.js",
        module_dir / "audit.js",
    )
    (module_dir / "package.json").write_text(
        '{"type":"module"}\n',
        encoding="utf-8",
    )
    (module_dir / "app.js").write_text(
        textwrap.dedent(
            """
            export async function api(path) {
              return new Promise((resolve) => {
                globalThis.__auditRequests.push({ path, resolve });
              });
            }
            """
        ),
        encoding="utf-8",
    )
    harness = tmp_path / "audit-harness.mjs"
    harness.write_text(textwrap.dedent(AUDIT_JS_HARNESS), encoding="utf-8")

    completed = subprocess.run(
        ["node", str(harness), str(module_dir / "audit.js"), scenario],
        capture_output=True,
        text=True,
        timeout=20,
        check=False,
    )

    assert completed.returncode == 0, completed.stderr or completed.stdout


def test_audit_module_ignores_out_of_order_responses(tmp_path):
    _run_audit_module_scenario(tmp_path, "out-of-order")


def test_audit_module_clears_global_error_after_successful_retry(tmp_path):
    _run_audit_module_scenario(tmp_path, "error-retry")
