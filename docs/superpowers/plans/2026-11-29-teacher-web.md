# Teacher Web PRD-Aligned Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development to implement this plan task-by-task. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Deliver a PRD-aligned teacher Web application and the teacher-only backend APIs required for roster, binding, template and task lifecycle management.

**Architecture:** Add focused teacher administration services and routes to the existing Flask API, then add an `/admin` Jinja page shell whose browser JavaScript calls those APIs. Existing Session, CSRF, ownership, audit, attendance and export services remain authoritative.

**Tech Stack:** Python 3.12, Flask/Jinja, SQLAlchemy 2, SQLite, openpyxl, qrcode, HTML, CSS, native JavaScript, pytest.

**Spec:** `docs/superpowers/specs/2026-11-29-teacher-web-design.md`

## Global Constraints

- Every subagent uses DeepSeek-Flash with reasoning effort `high`; DeepSeek-v4-pro is prohibited.
- Production behavior is introduced through a failing pytest test first.
- Teacher-only APIs require session authentication, CSRF on mutations, teacher ownership and class membership checks.
- All timestamps are stored in UTC and displayed in `Asia/Shanghai`.
- Raw images, embeddings, encrypted blobs, nonces, tags, keys and secrets never enter templates, browser payloads or audit details.
- Administrative lifecycle mutations and their audit records commit atomically.
- `attendance_record` keeps `UNIQUE(task_id, student_id)`.
- Task state uses server time and the order is cancelled, explicitly closed, scheduled, open, time-closed.
- No external frontend CDN or Node build chain.
- The UI uses approved tokens: Ink `#172033`, Muted `#697386`, Navy `#102A43`, Teal `#0F766E`, Teal Soft `#E7F5F2`, Blue `#2563A8`, Green `#067647`, Amber `#B7791F`, Red `#B42318`, Violet `#6941C6`, Background `#F3F6FA`, Border `#E2E8F0`.
- Desktop target is 1440px, fixed sidebar 238px, top bar 72px, no horizontal overflow at 1280px.
- T11 privacy settings and student-facing features remain documented future work and must not appear as fake controls.
- Venv, databases, photos, templates, secrets, keys and model weights must not be committed.

---

### Task 1: Explicit Task End and Cancellation

**Files:**
- Modify: `app/models.py`
- Modify: `app/services/attendance.py`
- Modify: `app/routes/tasks.py`
- Create: `migrations/2026-11-29_task_closed_at.sql`
- Create: `tests/test_task_lifecycle.py`

**Interfaces:**
- Consumes: `login_required`, `csrf_required`, `write_audit`, `utcnow`.
- Produces: `AttendanceTask.closed_at: datetime | None`.
- Produces: `POST /api/v1/tasks/<task_id>/end`.
- Produces: `POST /api/v1/tasks/<task_id>/cancel`.

- [ ] **Step 1: Write failing lifecycle tests**

```python
# tests/test_task_lifecycle.py
from app.extensions import db
from app.models import AttendanceTask, AuditLog, utcnow
from app.services.attendance import task_state
from tests.attendance_helpers import create_class, create_task


def test_teacher_can_end_owned_task_and_state_is_closed(
    app, logged_in_client
):
    class_id = create_class(app, class_code="WEB-END")
    task_id, _ = create_task(app, class_id=class_id)
    response = logged_in_client.post(
        f"/api/v1/tasks/{task_id}/end",
        json={"reason": "课堂提前结束"},
        headers=logged_in_client.csrf_headers,
    )
    assert response.status_code == 200
    with app.app_context():
        task = db.session.get(AttendanceTask, task_id)
        assert task.closed_at is not None
        assert task_state(task, utcnow()) == "closed"
        audit = db.session.execute(
            db.select(AuditLog).filter_by(
                event_type="attendance.task_ended"
            )
        ).scalar_one()
        assert audit.resource_id == str(task_id)


def test_cancelled_task_cannot_be_ended_again(app, logged_in_client):
    class_id = create_class(app, class_code="WEB-CANCEL")
    task_id, _ = create_task(app, class_id=class_id)
    first = logged_in_client.post(
        f"/api/v1/tasks/{task_id}/cancel",
        json={"reason": "课程取消"},
        headers=logged_in_client.csrf_headers,
    )
    second = logged_in_client.post(
        f"/api/v1/tasks/{task_id}/end",
        json={"reason": "重复结束"},
        headers=logged_in_client.csrf_headers,
    )
    assert first.status_code == 200
    assert second.status_code == 409
    assert second.get_json()["code"] == 20003
```

- [ ] **Step 2: Run the tests and observe RED**

Run:

```bash
.venv/bin/python -m pytest -q tests/test_task_lifecycle.py
```

Expected: FAIL because `closed_at` and the lifecycle routes do not exist.

- [ ] **Step 3: Add the model and migration**

```python
# app/models.py, inside AttendanceTask
closed_at = db.Column(db.DateTime(timezone=True))
```

```sql
-- migrations/2026-11-29_task_closed_at.sql
BEGIN;
ALTER TABLE attendance_task ADD COLUMN closed_at DATETIME;
COMMIT;
```

- [ ] **Step 4: Update state derivation**

```python
def task_state(task: AttendanceTask, now: datetime) -> str:
    if task.cancelled_at is not None:
        return "cancelled"
    if task.closed_at is not None:
        return "closed"
    current = _utc_naive(now)
    if current < _utc_naive(task.start_at):
        return "scheduled"
    if current >= _utc_naive(task.end_at):
        return "closed"
    return "open"
```

- [ ] **Step 5: Implement lifecycle routes**

```python
def _lifecycle_task(task_id: int) -> AttendanceTask | None:
    return db.session.execute(
        db.select(AttendanceTask).filter_by(
            id=task_id, teacher_id=g.teacher.id
        )
    ).scalar_one_or_none()


@bp.post("/<int:task_id>/end")
@login_required
@csrf_required
def end_task(task_id: int):
    task = _lifecycle_task(task_id)
    if task is None:
        return json_response(10004, "任务不存在", http_status=404)
    reason = str((request.get_json(silent=True) or {}).get("reason", "")).strip()
    if not reason or len(reason) > 120:
        return json_response(10001, "结束任务必须填写原因且不超过 120 字", http_status=400)
    if task.cancelled_at is not None:
        return json_response(20003, "任务已取消", http_status=409)
    if task.closed_at is None:
        task.closed_at = utcnow()
        write_audit(
            "attendance.task_ended", str(g.teacher.id),
            "attendance_task", str(task.id), "success",
            getattr(g, "request_id", None),
            {"reason": reason},
            actor_type="teacher",
        )
        db.session.commit()
    return json_response(data=_task_data(task))
```

Create the equivalent `/cancel` route that sets `cancelled_at`, rejects an
already-cancelled task with `20003`, and writes
`attendance.task_cancelled`.

- [ ] **Step 6: Run focused tests and commit**

Run:

```bash
.venv/bin/python -m pytest -q tests/test_task_lifecycle.py tests/test_tasks.py tests/test_checkin.py
```

Expected: PASS.

```bash
git add app/models.py app/services/attendance.py app/routes/tasks.py migrations/2026-11-29_task_closed_at.sql tests/test_task_lifecycle.py
git commit -m "feat: add explicit teacher task lifecycle"
```

---

### Task 2: Single-Student Roster Add and Edit

**Files:**
- Modify: `app/routes/roster.py`
- Create: `tests/test_roster_admin.py`

**Interfaces:**
- Consumes: `_owned_class`, `ClassStudent`, `Student`, `write_audit`.
- Produces: `POST /api/v1/classes/<class_id>/roster/students`.
- Produces: `PATCH /api/v1/classes/<class_id>/roster/students/<student_id>`.

- [ ] **Step 1: Write failing roster tests**

```python
def test_teacher_adds_one_student_to_owned_class(app, logged_in_client):
    class_id = create_class(app, class_code="ROSTER-ADD")
    response = logged_in_client.post(
        f"/api/v1/classes/{class_id}/roster/students",
        json={"student_no": "WEB-ADD-1", "name": "新增学生"},
        headers=logged_in_client.csrf_headers,
    )
    assert response.status_code == 200
    assert response.get_json()["data"]["student_no"] == "WEB-ADD-1"


def test_teacher_edits_name_without_changing_student_number(
    app, logged_in_client
):
    class_id = create_class(app, class_code="ROSTER-EDIT")
    student_id = create_student(
        app, class_id=class_id, student_no="WEB-EDIT-1", name="原姓名"
    )
    response = logged_in_client.patch(
        f"/api/v1/classes/{class_id}/roster/students/{student_id}",
        json={"name": "新姓名"},
        headers=logged_in_client.csrf_headers,
    )
    assert response.status_code == 200
    assert response.get_json()["data"]["student_no"] == "WEB-EDIT-1"
    assert response.get_json()["data"]["name"] == "新姓名"
```

- [ ] **Step 2: Run RED**

Run:

```bash
.venv/bin/python -m pytest -q tests/test_roster_admin.py
```

Expected: FAIL with route `404`.

- [ ] **Step 3: Implement add and edit**

```python
@bp.post("/<int:class_id>/roster/students")
@login_required
@csrf_required
def add_roster_student(class_id: int):
    class_group = _owned_class(class_id)
    if class_group is None:
        return json_response(10004, "班级不存在", http_status=404)
    payload = request.get_json(silent=True) or {}
    student_no = str(payload.get("student_no", "")).strip()
    name = str(payload.get("name", "")).strip()
    if not student_no or not name:
        return json_response(10001, "学号和姓名不能为空", http_status=400)
    student = db.session.execute(
        db.select(Student).filter_by(student_no=student_no)
    ).scalar_one_or_none()
    if student is None:
        student = Student(student_no=student_no, name=name)
        db.session.add(student)
        db.session.flush()
    elif student.status != "active" or student.name != name:
        return json_response(10001, "学号与已有学生冲突", http_status=409)
    link = db.session.execute(
        db.select(ClassStudent).filter_by(
            class_id=class_id, student_id=student.id
        )
    ).scalar_one_or_none()
    if link is not None and link.is_active:
        return json_response(10001, "学生已在班级名单中", http_status=409)
    if link is None:
        link = ClassStudent(class_id=class_id, student_id=student.id)
        db.session.add(link)
    else:
        link.is_active = True
        link.inactive_at = None
    write_audit(
        "roster.student_added", str(g.teacher.id), "student",
        str(student.id), "success", getattr(g, "request_id", None),
        {"class_id": class_id}, actor_type="teacher",
    )
    db.session.commit()
    return json_response(data=_roster_data(link))
```

For `PATCH`, require a non-empty name, verify the active class membership, update
only `student.name`, write `roster.student_updated`, and return `_roster_data`.

- [ ] **Step 4: Run focused tests and commit**

Run:

```bash
.venv/bin/python -m pytest -q tests/test_roster_admin.py tests/test_roster.py
```

Expected: PASS.

```bash
git add app/routes/roster.py tests/test_roster_admin.py
git commit -m "feat: add single-student roster management"
```

---

### Task 3: Teacher Student Detail Read Model

**Files:**
- Create: `app/services/student_admin.py`
- Create: `app/routes/student_admin.py`
- Modify: `app/__init__.py`
- Modify: `app/routes/roster.py`
- Create: `tests/test_student_admin.py`

**Interfaces:**
- Produces: `StudentAdminNotFound`.
- Produces: `StudentAdminConflict(code: int, message: str, http_status: int)`.
- Produces: `_owned_student(teacher_id: int, class_id: int, student_id: int) -> ClassStudent`.
- Produces: `student_detail(teacher_id: int, class_id: int, student_id: int) -> dict`.
- Produces: `GET /api/v1/classes/<class_id>/students/<student_id>`.
- Extends roster rows with `bound`, `consent_granted`, `template_status`,
  `active_template_count` and `model_version`.
- Returned template metadata keys: `id`, `status`, `model_version`, `sample_no`, `created_at`.
- The return model never contains `encrypted_blob`, `nonce`, `tag`, `embedding`, or `image`.

- [ ] **Step 1: Write failing detail and redaction tests**

```python
def test_student_detail_exposes_state_without_biometric_content(
    app, logged_in_client
):
    class_id, student_id, student_client = _bound_enrolled_student(app)
    response = logged_in_client.get(
        f"/api/v1/classes/{class_id}/students/{student_id}"
    )
    assert response.status_code == 200
    data = response.get_json()["data"]
    assert data["student_no"]
    assert data["binding"]["bound"] is True
    assert data["templates"][0]["status"] == "active"
    rendered = response.get_data(as_text=True).lower()
    for forbidden in ("encrypted_blob", "nonce", "tag", "embedding", "image"):
        assert forbidden not in rendered
```

- [ ] **Step 2: Run RED**

Run:

```bash
.venv/bin/python -m pytest -q tests/test_student_admin.py
```

Expected: FAIL because the service and route do not exist.

- [ ] **Step 3: Implement the read model**

```python
def student_detail(teacher_id: int, class_id: int, student_id: int) -> dict:
    link = _owned_student(teacher_id, class_id, student_id)
    student = link.student
    identity = db.session.execute(
        db.select(WechatIdentity).filter_by(student_id=student.id)
    ).scalar_one_or_none()
    consent = db.session.execute(
        db.select(ConsentRecord)
        .filter_by(student_id=student.id, revoked_at=None)
        .order_by(ConsentRecord.granted_at.desc())
    ).scalars().first()
    templates = db.session.execute(
        db.select(FaceTemplate)
        .filter_by(student_id=student.id)
        .order_by(FaceTemplate.id.desc())
    ).scalars().all()
    audits = db.session.execute(
        db.select(AuditLog)
        .filter_by(resource_type="student", resource_id=str(student.id))
        .order_by(AuditLog.created_at.desc(), AuditLog.id.desc())
        .limit(50)
    ).scalars().all()
    classes = db.session.execute(
        db.select(ClassGroup)
        .join(ClassStudent, ClassStudent.class_id == ClassGroup.id)
        .filter(
            ClassStudent.student_id == student.id,
            ClassStudent.is_active.is_(True),
            ClassGroup.teacher_id == teacher_id,
        )
        .order_by(ClassGroup.name)
    ).scalars().all()
    return {
        "student_id": student.id,
        "student_no": student.student_no,
        "name": student.name,
        "classes": [
            {"id": item.id, "class_code": item.class_code, "name": item.name}
            for item in classes
        ],
        "binding": {"bound": identity is not None},
        "consent": {"granted": consent is not None, "notice_version": consent.notice_version if consent else None},
        "templates": [
            {
                "id": item.id,
                "status": item.status,
                "model_version": item.model_version,
                "sample_no": item.sample_no,
                "created_at": utc_isoformat(item.created_at),
            }
            for item in templates
        ],
        "timeline": [
            {"event_type": item.event_type, "result": item.result, "created_at": utc_isoformat(item.created_at)}
            for item in audits
        ],
    }
```

- [ ] **Step 4: Define ownership errors and extend roster summaries**

```python
class StudentAdminNotFound(Exception):
    pass


class StudentAdminConflict(Exception):
    def __init__(self, code: int, message: str, http_status: int):
        super().__init__(message)
        self.code = code
        self.message = message
        self.http_status = http_status


def _owned_student(teacher_id, class_id, student_id) -> ClassStudent:
    link = db.session.execute(
        db.select(ClassStudent)
        .join(ClassGroup, ClassStudent.class_id == ClassGroup.id)
        .filter(
            ClassStudent.class_id == class_id,
            ClassStudent.student_id == student_id,
            ClassStudent.is_active.is_(True),
            ClassGroup.teacher_id == teacher_id,
        )
    ).scalar_one_or_none()
    if link is None:
        raise StudentAdminNotFound()
    return link
```

In `app/routes/roster.py`, extend `list_roster` using bulk queries for all
`student_id` values in the current page, not one query per student:

```python
identities = set(db.session.execute(
    db.select(WechatIdentity.student_id).where(
        WechatIdentity.student_id.in_(student_ids)
    )
).scalars())
consents = set(db.session.execute(
    db.select(ConsentRecord.student_id).where(
        ConsentRecord.student_id.in_(student_ids),
        ConsentRecord.revoked_at.is_(None),
    )
).scalars())
templates = {}
for item in db.session.execute(
    db.select(FaceTemplate).where(FaceTemplate.student_id.in_(student_ids))
).scalars():
    templates.setdefault(item.student_id, []).append(item)
```

Return the five summary keys from the spec for every roster row.

- [ ] **Step 5: Register the route and test ownership**

```python
@bp.get("/<int:class_id>/students/<int:student_id>")
@login_required
def get_student(class_id: int, student_id: int):
    try:
        data = student_detail(g.teacher.id, class_id, student_id)
    except StudentAdminNotFound:
        return json_response(10004, "学生不在当前教师班级中", http_status=404)
    return json_response(data=data)
```

Register the blueprint in `create_app`. Add a cross-teacher test that expects
`404`/`10004`.

- [ ] **Step 6: Run tests and commit**

Run:

```bash
.venv/bin/python -m pytest -q tests/test_student_admin.py tests/test_audit.py
```

Expected: PASS.

```bash
git add app/services/student_admin.py app/routes/student_admin.py app/routes/roster.py app/__init__.py tests/test_student_admin.py
git commit -m "feat: expose scoped teacher student details"
```

---

### Task 4: Student Binding and Template Lifecycle Actions

**Files:**
- Modify: `app/services/student_admin.py`
- Modify: `app/routes/student_admin.py`
- Modify: `tests/test_student_admin.py`

**Interfaces:**
- Produces: `unbind_student(teacher_id, class_id, student_id, reason)`.
- Produces: `activate_template(teacher_id, class_id, student_id, template_id, reason)`.
- Produces: `deactivate_template(teacher_id, class_id, student_id, template_id, reason)`.
- Produces: `request_re_enrollment(teacher_id, class_id, student_id, reason) -> str`.
- Produces routes under `/api/v1/classes/<class_id>/students/<student_id>/...`.

- [ ] **Step 1: Write failing action tests**

```python
def test_unbind_removes_identity_and_prevents_student_access(
    app, logged_in_client
):
    class_id, student_id, student_client = _bound_enrolled_student(app)
    response = logged_in_client.post(
        f"/api/v1/classes/{class_id}/students/{student_id}/unbind",
        json={"reason": "学生转班"},
        headers=logged_in_client.csrf_headers,
    )
    assert response.status_code == 200
    assert student_client.get("/api/v1/student/me").status_code == 401


def test_re_enrollment_deactivates_templates_and_returns_one_time_token(
    app, logged_in_client
):
    class_id, student_id, _ = _bound_enrolled_student(app)
    response = logged_in_client.post(
        f"/api/v1/classes/{class_id}/students/{student_id}/re-enrollment",
        json={"reason": "模型重新采集"},
        headers=logged_in_client.csrf_headers,
    )
    assert response.status_code == 200
    assert response.get_json()["data"]["enrollment_token"]
    with app.app_context():
        statuses = db.session.execute(
            db.select(FaceTemplate.status).filter_by(student_id=student_id)
        ).scalars().all()
        assert "active" not in statuses
```

- [ ] **Step 2: Run RED**

Run:

```bash
.venv/bin/python -m pytest -q tests/test_student_admin.py -k 'unbind or re_enrollment'
```

Expected: FAIL with route `404`.

- [ ] **Step 3: Implement transactional actions**

Use the existing `_begin_immediate()` helper pattern:

```python
def _begin_immediate() -> None:
    db.session.rollback()
    if db.engine.dialect.name == "sqlite":
        db.session.execute(db.text("BEGIN IMMEDIATE"))
    else:
        db.session.begin()


def unbind_student(teacher_id, class_id, student_id, reason):
    _begin_immediate()
    _owned_student(teacher_id, class_id, student_id)
    db.session.execute(delete(WechatIdentity).where(WechatIdentity.student_id == student_id))
    db.session.execute(
        delete(EnrollmentToken).where(
            EnrollmentToken.student_id == student_id,
            EnrollmentToken.used_at.is_(None),
        )
    )
    for template in db.session.execute(
        db.select(FaceTemplate).filter_by(student_id=student_id, status="active")
    ).scalars():
        template.status = "inactive"
    write_audit(
        "student.binding_removed", str(teacher_id), "student",
        str(student_id), "success", getattr(g, "request_id", None),
        {"reason": reason[:120], "class_id": class_id},
        actor_type="teacher",
    )
    db.session.commit()
```

For activation:

```python
if not current_consent:
    raise StudentAdminConflict(30006, "学生未同意人脸处理", 409)
if template.model_version != current_app.config["FACE_MODEL_VERSION"]:
    raise StudentAdminConflict(30004, "模板模型版本不兼容", 409)
template.status = "active"
```

For deactivation, require an owned template, set `inactive`, and audit.
For re-enrollment, set all active templates to `inactive`, call
`issue_enrollment_token(str(student_id), commit=False)`, audit
`student.re_enrollment_requested`, commit, and return the raw token once.

- [ ] **Step 4: Add CSRF, ownership, reason and consent tests**

Cover:

- missing/blank `reason` -> `10001`;
- wrong teacher -> `10004`;
- missing CSRF -> `10003`;
- activation without current consent -> `30006`;
- incompatible model version -> `30004`;
- unbind/re-enrollment audit records contain no token, blob or embedding.

- [ ] **Step 5: Run focused tests and commit**

Run:

```bash
.venv/bin/python -m pytest -q tests/test_student_admin.py tests/test_face_enrollment.py tests/test_student_identity.py
```

Expected: PASS.

```bash
git add app/services/student_admin.py app/routes/student_admin.py tests/test_student_admin.py
git commit -m "feat: add teacher student lifecycle actions"
```

---

### Task 5: Web Blueprint, Authentication Shell and Design System

**Files:**
- Create: `app/web.py`
- Modify: `app/__init__.py`
- Create: `app/templates/admin/base.html`
- Create: `app/templates/admin/login.html`
- Create: `app/templates/admin/change_password.html`
- Create: `app/static/admin/app.css`
- Create: `app/static/admin/app.js`
- Create: `tests/test_web_foundation.py`

**Interfaces:**
- Produces: `/admin/login`.
- Produces: `/admin/change-password`.
- Produces: `/admin`.
- Produces: `web_login_required`, which redirects instead of returning JSON.
- Produces: template globals `csrf_token` and `current_teacher`.

- [ ] **Step 1: Write failing page tests**

```python
def test_admin_redirects_anonymous_user_to_login(client):
    response = client.get("/admin")
    assert response.status_code == 302
    assert response.headers["Location"].endswith("/admin/login")


def test_must_change_password_blocks_dashboard(app, logged_in_client):
    with app.app_context():
        teacher = db.session.execute(db.select(Teacher)).scalar_one()
        teacher.must_change_password = True
        db.session.commit()
    response = logged_in_client.get("/admin")
    assert response.status_code == 302
    assert response.headers["Location"].endswith("/admin/change-password")


def test_login_page_contains_local_assets_and_csrf_meta(client):
    response = client.get("/admin/login")
    body = response.get_data(as_text=True)
    assert "/static/admin/app.css" in body
    assert 'name="csrf-token"' in body
    assert "cdn." not in body
```

- [ ] **Step 2: Run RED**

Run:

```bash
.venv/bin/python -m pytest -q tests/test_web_foundation.py
```

Expected: FAIL with `/admin` 404.

- [ ] **Step 3: Implement the Web blueprint**

```python
bp = Blueprint("web", __name__, url_prefix="/admin")


def _teacher() -> Teacher | None:
    teacher_id = session.get("teacher_id")
    teacher = db.session.get(Teacher, teacher_id) if teacher_id else None
    return teacher if teacher and teacher.is_active else None


def web_login_required(view):
    @wraps(view)
    def wrapped(*args, **kwargs):
        teacher = _teacher()
        if teacher is None:
            return redirect(url_for("web.login", next=request.path))
        if teacher.must_change_password and request.endpoint != "web.change_password":
            return redirect(url_for("web.change_password"))
        g.teacher = teacher
        return view(*args, **kwargs)
    return wrapped


@bp.get("/login")
def login():
    return render_template("admin/login.html", csrf_token=get_csrf_token())


@bp.get("/change-password")
def change_password():
    if _teacher() is None:
        return redirect(url_for("web.login"))
    return render_template("admin/change-password.html", csrf_token=get_csrf_token())
```

Register the blueprint. `base.html` contains the 238px sidebar, 72px top bar,
navigation links for dashboard, classes, tasks and audit, request-ID error
region and a CSRF meta element. Load `app.js` with
`<script type="module" src="...">`; it implements:

```javascript
const csrf = document.querySelector('meta[name="csrf-token"]')?.content || "";
export async function api(path, options = {}) {
  const response = await fetch(path, {
    credentials: "same-origin",
    ...options,
    headers: {
      "Content-Type": "application/json",
      "X-CSRF-Token": csrf,
      ...(options.headers || {}),
    },
  });
  const body = await response.json();
  if (body.code === 10002) window.location.assign("/admin/login");
  return { response, body };
}
```

Use the approved colors and dimensions from Global Constraints. No CDN fonts,
scripts or icons.

- [ ] **Step 4: Run tests and commit**

Run:

```bash
.venv/bin/python -m pytest -q tests/test_web_foundation.py tests/test_auth.py
```

Expected: PASS.

```bash
git add app/web.py app/__init__.py app/templates/admin/base.html app/templates/admin/login.html app/templates/admin/change_password.html app/static/admin/app.css app/static/admin/app.js tests/test_web_foundation.py
git commit -m "feat: add teacher web application shell"
```

---

### Task 6: Dashboard, Classes, Roster, T04 Drawer and Import

**Files:**
- Modify: `app/web.py`
- Create: `app/templates/admin/dashboard.html`
- Create: `app/templates/admin/classes.html`
- Create: `app/templates/admin/import_roster.html`
- Create: `app/static/admin/dashboard.js`
- Create: `app/static/admin/classes.js`
- Create: `tests/test_web_roster_pages.py`

**Interfaces:**
- Consumes: classes, roster, enrollment-token and student-admin APIs from Tasks 2-4.
- Produces: `/admin`, `/admin/classes`, `/admin/classes/import`.
- Produces: T04 drawer markup and actions inside `classes.html`.

- [ ] **Step 1: Write failing page and ownership tests**

```python
def test_dashboard_renders_metrics_and_task_root(logged_in_client):
    response = logged_in_client.get("/admin")
    body = response.get_data(as_text=True)
    assert response.status_code == 200
    assert "近 7 天任务" in body
    assert 'id="dashboard-metrics"' in body
    assert 'id="recent-tasks"' in body


def test_classes_page_contains_roster_and_t04_regions(logged_in_client):
    response = logged_in_client.get("/admin/classes")
    body = response.get_data(as_text=True)
    assert 'id="class-selector"' in body
    assert 'id="roster-table"' in body
    assert 'id="student-detail-drawer"' in body
    assert "导入 Excel" in body


def test_import_page_contains_upload_and_preview(logged_in_client):
    response = logged_in_client.get("/admin/classes/import")
    body = response.get_data(as_text=True)
    assert 'id="roster-import-form"' in body
    assert 'id="import-result"' in body
```

- [ ] **Step 2: Run RED**

Run:

```bash
.venv/bin/python -m pytest -q tests/test_web_roster_pages.py
```

Expected: FAIL because page routes/templates do not exist.

- [ ] **Step 3: Implement the server dashboard adapter**

Use `attendance_rows(task.id)` for teacher-owned tasks and count:

```python
def _dashboard_snapshot(teacher_id: int) -> dict:
    tasks = db.session.execute(
        db.select(AttendanceTask)
        .filter_by(teacher_id=teacher_id)
        .order_by(AttendanceTask.start_at.desc())
    ).scalars().all()
    week_start = utcnow() - timedelta(days=7)
    week_tasks = [task for task in tasks if task.start_at >= week_start]
    week_rows = {
        task.id: attendance_rows(task.id) for task in week_tasks
    }
    recent = tasks[:6]
    recent_rows = {
        task.id: week_rows.get(task.id) or attendance_rows(task.id)
        for task in recent
    }
    all_week_rows = [row for rows in week_rows.values() for row in rows]
    return {
        "metrics": {
            "task_count": len(week_tasks),
            "student_count": len({
                row["student_id"] for row in all_week_rows
            }),
            "recognition_failed": sum(
                row["status"] == "recognition_failed"
                for row in all_week_rows
            ),
            "unregistered": sum(
                row["status"] in {"unregistered", "consent_missing", "template_unavailable"}
                for row in all_week_rows
            ),
        },
        "recent": [
            {
                "task": task,
                "state": task_state(task, utcnow()),
                "rows": recent_rows[task.id],
            }
            for task in recent
        ],
    }
```

Render it in `dashboard.html`; JavaScript filters and updates links only.

- [ ] **Step 4: Implement roster and T04 behavior**

`classes.js` must:

1. load `/api/v1/classes`;
2. load selected `/api/v1/classes/<id>/roster`;
3. render binding/template status directly from the enriched roster response;
4. issue tokens through `/api/v1/enrollment-tokens`;
5. add/edit through Task 2 APIs;
6. open T04 and perform Task 4 actions;
7. require a reason and `window.confirm` for unbind/deactivate/re-enrollment.

Use `<dialog>` for T04 and error/loading regions already present in the template.

- [ ] **Step 5: Implement import interaction**

`import_roster.html` uses `multipart/form-data` with the selected class and
`file`. It does not set `Content-Type` manually. On success it links to
`/admin/classes?class_id=<id>`; on failure it renders the returned message while
leaving the current roster unchanged.

- [ ] **Step 6: Run tests and commit**

Run:

```bash
.venv/bin/python -m pytest -q tests/test_web_roster_pages.py tests/test_web_foundation.py tests/test_roster_admin.py tests/test_student_admin.py
```

Expected: PASS.

```bash
git add app/web.py app/templates/admin/dashboard.html app/templates/admin/classes.html app/templates/admin/import_roster.html app/static/admin/dashboard.js app/static/admin/classes.js tests/test_web_roster_pages.py
git commit -m "feat: add teacher dashboard roster and student management"
```

---

### Task 7: Task Creation, Results, Correction, Lifecycle and QR

**Files:**
- Modify: `pyproject.toml`
- Modify: `app/web.py`
- Create: `app/templates/admin/task_new.html`
- Create: `app/templates/admin/task_detail.html`
- Create: `app/templates/admin/task_qr.html`
- Create: `app/static/admin/tasks.js`
- Create: `tests/test_web_task_pages.py`

**Interfaces:**
- Consumes: Tasks 1 and 2 plus existing task, attendance, adjustment and export APIs.
- Produces: `/admin/tasks/new`.
- Produces: `/admin/tasks/<task_id>`.
- Produces: `/admin/tasks/<task_id>/qrcode`.

- [ ] **Step 1: Write failing task page tests**

```python
def test_task_new_page_contains_required_fields(logged_in_client):
    response = logged_in_client.get("/admin/tasks/new")
    body = response.get_data(as_text=True)
    for field_id in ("class_id", "course_name", "start_at", "end_at"):
        assert f'id="{field_id}"' in body
    assert 'id="task-preview"' in body


def test_task_detail_and_correction_dialog_render(
    app, logged_in_client
):
    class_id = create_class(app, class_code="WEB-DETAIL")
    task_id, _ = create_task(app, class_id=class_id)
    response = logged_in_client.get(f"/admin/tasks/{task_id}")
    body = response.get_data(as_text=True)
    assert 'id="attendance-results"' in body
    assert 'id="correction-dialog"' in body
    assert "导出 Excel" in body


def test_qr_route_returns_svg_for_owned_task(app, logged_in_client):
    class_id = create_class(app, class_code="WEB-QR")
    task_id, _ = create_task(app, class_id=class_id)
    response = logged_in_client.get(f"/admin/tasks/{task_id}/qrcode")
    assert response.status_code == 200
    assert response.mimetype == "image/svg+xml"
```

- [ ] **Step 2: Run RED**

Run:

```bash
.venv/bin/python -m pytest -q tests/test_web_task_pages.py
```

Expected: FAIL because the routes do not exist.

- [ ] **Step 3: Add qrcode and implement the QR route**

Add `qrcode>=8,<9` to runtime dependencies. Generate an SVG from:

```python
payload = json.dumps(
    {"public_id": task.public_id, "checkin_path": f"/checkin/{task.public_id}"},
    ensure_ascii=False,
    separators=(",", ":"),
)
buffer = BytesIO()
image = qrcode.make(payload, image_factory=qrcode.image.svg.SvgPathImage)
image.save(buffer)
return Response(buffer.getvalue(), mimetype="image/svg+xml")
```

- [ ] **Step 4: Implement task forms and result behavior**

`tasks.js` must:

- submit `POST /api/v1/tasks` with offset-aware start/end values;
- display returned QR/public ID;
- load `GET /api/v1/tasks/<id>/attendance`;
- filter student rows by status;
- submit correction with `target_status` and reason;
- call `/end` and `/cancel`, then reload;
- download the server export endpoint;
- render explicit loading, empty and error regions.

The correction dialog lists present, absent, excused and revoked and has a
120-character reason field. It never displays thresholds, embeddings or image
contents.

- [ ] **Step 5: Run tests and commit**

Run:

```bash
.venv/bin/python -m pytest -q tests/test_web_task_pages.py tests/test_task_lifecycle.py tests/test_results.py tests/test_export.py
```

Expected: PASS.

```bash
git add pyproject.toml app/web.py app/templates/admin/task_new.html app/templates/admin/task_detail.html app/templates/admin/task_qr.html app/static/admin/tasks.js tests/test_web_task_pages.py
git commit -m "feat: add teacher task workflow and QR pages"
```

---

### Task 8: Audit Filters, Privacy Requests and Admin Log Page

**Files:**
- Modify: `app/routes/audit.py`
- Modify: `app/web.py`
- Create: `app/templates/admin/audit.html`
- Create: `app/static/admin/audit.js`
- Create: `tests/test_web_audit_page.py`

**Interfaces:**
- Extends audit query with `q`, `start_at`, `end_at`, `actor_id`.
- Produces: `/admin/audit`.
- Consumes: `GET /api/v1/audit` and `GET /api/v1/privacy/requests`.

- [ ] **Step 1: Write failing filter and page tests**

```python
def test_audit_filters_are_teacher_scoped(app, logged_in_client):
    response = logged_in_client.get(
        "/api/v1/audit?q=privacy&actor_id=1"
        "&start_at=2026-01-01T00:00:00Z"
        "&end_at=2026-12-31T23:59:59Z"
    )
    assert response.status_code == 200


def test_audit_page_renders_filters_and_privacy_table(logged_in_client):
    response = logged_in_client.get("/admin/audit")
    body = response.get_data(as_text=True)
    assert 'id="audit-filter-form"' in body
    assert 'id="audit-table"' in body
    assert 'id="privacy-request-table"' in body
    assert "原图" in body
```

- [ ] **Step 2: Run RED**

Run:

```bash
.venv/bin/python -m pytest -q tests/test_web_audit_page.py
```

Expected: FAIL because the Web page and filters do not exist.

- [ ] **Step 3: Implement audit filters**

Parse dates with the existing offset-aware helper pattern. Add SQL predicates:

```python
if actor_id:
    statement = statement.where(AuditLog.actor_id == actor_id)
if start_at:
    statement = statement.where(AuditLog.created_at >= start_at)
if end_at:
    statement = statement.where(AuditLog.created_at <= end_at)
if query:
    needle = f"%{query}%"
    statement = statement.where(or_(
        AuditLog.event_type.ilike(needle),
        AuditLog.actor_id.ilike(needle),
        AuditLog.resource_type.ilike(needle),
        AuditLog.resource_id.ilike(needle),
        AuditLog.detail_json.ilike(needle),
    ))
```

Invalid or timezone-less dates return `10001`.

- [ ] **Step 4: Implement the audit page**

`audit.js` loads audit and privacy requests in parallel, renders text status
labels, and applies event/date/actor/search filters. Teacher scoping stays in the
API. An export button is omitted because no server audit-export contract exists.

- [ ] **Step 5: Run tests and commit**

Run:

```bash
.venv/bin/python -m pytest -q tests/test_web_audit_page.py tests/test_audit.py tests/test_privacy.py
```

Expected: PASS.

```bash
git add app/routes/audit.py app/web.py app/templates/admin/audit.html app/static/admin/audit.js tests/test_web_audit_page.py
git commit -m "feat: add teacher audit and privacy visibility"
```

---

### Task 9: Documentation, Browser Smoke and Final Verification

**Files:**
- Modify: `README.md`
- Modify: `docs/API.md`
- Modify: `docs/DEPLOYMENT.md`
- Create: `docs/execution/2026-11-29-teacher-web-log.md`
- Modify: `.github/workflows/backend-ci.yml`

**Interfaces:**
- Documents all new APIs and `/admin` pages.
- Runs the full pytest suite and a real-browser smoke.

- [ ] **Step 1: Document new API and deployment behavior**

Add every Task 1-4 endpoint, body, reason rule, audit event and error response to
`docs/API.md`. Document `/admin`, static assets, QR generation and the migration
in README/deployment docs.

- [ ] **Step 2: Add CI checks**

The existing Python job runs full pytest. Add a static check:

```yaml
- name: Check teacher Web assets
  run: |
    python -m compileall -q app
    test -f app/templates/admin/base.html
    test -f app/static/admin/app.css
    test -f app/static/admin/app.js
```

Do not add a Node installation because the design forbids a Node build chain.

- [ ] **Step 3: Run the complete backend suite**

Run:

```bash
.venv/bin/python -m pytest -q
```

Expected: all tests pass with zero failures.

- [ ] **Step 4: Run a real-browser smoke**

Use the available browser automation skill/tooling against a seeded local app:

1. open `/admin/login`;
2. login;
3. import a two-student roster;
4. create a task;
5. open details and QR;
6. apply one correction;
7. download Excel;
8. open audit.

Record the commands, URLs and observed results in
`docs/execution/2026-11-29-teacher-web-log.md`.

- [ ] **Step 5: Run security and consistency checks**

Run:

```bash
.venv/bin/python -m compileall -q app scripts
.venv/bin/python -m pip check
git diff --check
git ls-files | rg -i '\.(db|db-wal|db-shm|sqlite|sqlite3|pem|key|pt|pth|jpg|jpeg|png|webp)$'
```

Expected: the sensitive-file command returns no tracked artifacts.

- [ ] **Step 6: Commit docs and hand off for review**

```bash
git add README.md docs/API.md docs/DEPLOYMENT.md docs/execution/2026-11-29-teacher-web-log.md .github/workflows/backend-ci.yml
git commit -m "docs: document teacher web workflow"
```

Return the commit hashes, full-suite evidence, browser-smoke evidence, residual
risks and any unimplemented future items. Do not push or merge without controller
review.
