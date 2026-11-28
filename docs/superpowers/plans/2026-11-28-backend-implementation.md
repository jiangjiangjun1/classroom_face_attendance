# Classroom Face Attendance Backend Implementation Plan

> **For agentic workers:** REQUIRED SUB-SKILL: Use superpowers:subagent-driven-development. Steps use checkbox (`- [ ]`) syntax for tracking.

**Goal:** Implement a runnable Flask + SQLite backend for the approved V1.0 PRD and V1.2 Figma design.

**Architecture:** Use a Flask application factory with blueprints, SQLAlchemy ORM, service-layer business rules, and a pluggable face engine. Teacher APIs manage roster, tasks and corrections; student APIs manage WeChat identity, consent, enrollment and check-in. SQLite enforces attendance-record uniqueness, while all mutable task status is derived from server time.

**Tech Stack:** Python 3.12, Flask, SQLAlchemy 2, SQLite, cryptography, openpyxl, PyTorch/OpenCV/facenet-pytorch for the real face adapter, pytest for tests.

**Spec:** `/Users/jiangjiang/Documents/Codex/2026-11-09/zhe/outputs/课堂人脸考勤系统PRD_V1.0.md`

## Global Constraints

- Face feature output is exactly 128 dimensions after the MobileNetV2 projection layer, followed by L2 normalization and cosine similarity.
- Face templates are encrypted with AES-256-GCM before storage.
- `attendance_record` has `UNIQUE(task_id, student_id)`.
- Task boundaries are evaluated with server time, never client time.
- Check-in verifies login, task, time, class roster, consent, active template and duplicate status before writing.
- Default behavior does not persist raw face images.
- Original face images, templates, secrets, real student data and test databases must never be committed.
- Teacher endpoints require session authentication; student data endpoints require the authenticated student identity.
- Acceptance targets are FAR <= 1%, TAR@FAR=1% >= 90%, EER <= 5%; no mock result may be reported as model validation.
- Every production behavior is introduced through a failing pytest test first.

---

### Task 1: Application Skeleton, Database Models and Teacher Authentication

**Files:**
- Create: `pyproject.toml`, `.gitignore`, `.env.example`
- Create: `app/__init__.py`, `app/config.py`, `app/extensions.py`, `app/models.py`
- Create: `app/security.py`, `app/responses.py`
- Create: `app/routes/__init__.py`, `app/routes/auth.py`, `app/routes/classes.py`, `app/routes/roster.py`
- Create: `tests/conftest.py`, `tests/test_app.py`, `tests/test_auth.py`, `tests/test_models.py`

**Interfaces:**
- `create_app(config: dict | None = None) -> Flask`
- `db` is a SQLAlchemy instance exported from `app.extensions`.
- `hash_password(str) -> str`, `verify_password(str, str) -> bool`
- `ensure_teacher(app)`, `login_required(view)`
- `json_response(code=0, message="ok", data=None, request_id=None, http_status=200)`

- [x] Create a venv with Python 3.12 and install Flask, SQLAlchemy, cryptography, openpyxl and pytest.
- [x] Write failing tests for app startup, password hashing, teacher auth, role enforcement, class/student models and unique student numbers.
- [x] Implement models: `Teacher`, `ClassGroup`, `Student`, `ClassStudent`, `WechatIdentity`, `EnrollmentToken`, `ConsentRecord`, `FaceTemplate`, `AttendanceTask`, `AttendanceAttempt`, `AttendanceRecord`, `ManualAdjustment`, `AuditLog`.
- [x] Implement teacher login/logout/session endpoints under `/api/v1/auth`.
- [x] Implement class/roster create/list/import with stable `class_id`, roster uniqueness and validation.
- [x] Run `pytest -q tests/test_app.py tests/test_auth.py tests/test_models.py`.
- [x] Commit Task 1.

### Task 2: Student Identity, Consent and Face Enrollment

**Files:**
- Create: `app/services/__init__.py`
- Create: `app/wechat.py`, `app/services/tokens.py`, `app/services/face.py`, `app/services/crypto.py`
- Create: `app/routes/student.py`, `app/routes/faces.py`
- Create: `tests/test_student_identity.py`, `tests/test_face_enrollment.py`, `tests/test_crypto.py`

**Interfaces:**
- `WechatClient.exchange_code(code: str) -> str`
- `issue_enrollment_token(student_id: str) -> str`
- `consume_enrollment_token(raw_token: str, student_id: str) -> bool`
- `FaceEngine.extract(image_bytes: bytes) -> list[float]`
- `TemplateCipher.encrypt(json: str) -> dict[str, str]`, `decrypt(payload: dict[str, str]) -> str`
- Student session endpoints: `/api/v1/student/session`, `/api/v1/student/bind`
- Consent and face endpoints: `/api/v1/student/consent`, `/api/v1/student/consent/revoke`, `/api/v1/faces/enroll`

- [ ] Write failing tests for one-time binding, one WeChat identity per student, consent gating, 128-dimensional template validation, AES-GCM roundtrip and tamper rejection.
- [ ] Implement a configurable WeChat exchange client with a deterministic mock mode used only in tests/local demo.
- [ ] Implement token hashing, expiry and one-time consumption.
- [ ] Implement `MockFaceEngine` for tests and a lazy `MobileNetFaceEngine` adapter that requires configured weights and produces 128D normalized embeddings.
- [ ] Implement AES-256-GCM with random nonce and student/model-version AAD.
- [ ] Implement consent records and face-template lifecycle.
- [ ] Run `pytest -q tests/test_student_identity.py tests/test_face_enrollment.py tests/test_crypto.py`.
- [ ] Commit Task 2.

### Task 3: Attendance Tasks, Check-In, Results and Manual Correction

**Files:**
- Create: `app/services/attendance.py`, `app/routes/tasks.py`, `app/routes/attendance.py`
- Create: `app/exporter.py`
- Create: `tests/test_tasks.py`, `tests/test_checkin.py`, `tests/test_results.py`, `tests/test_export.py`

**Interfaces:**
- `task_state(task: AttendanceTask, now: datetime) -> str`
- `check_in(student, task, image_bytes, idempotency_key) -> CheckInResult`
- `attendance_rows(task_id) -> list[dict]`
- `adjust_attendance(task_id, student_id, target_status, reason, teacher_id) -> None`
- `export_attendance(task_id) -> bytes`

- [ ] Write failing tests for task creation, server-time state, class mismatch, expired/early check-in, duplicate idempotency, unique constraint under concurrent requests, absence calculation, failed-attempt retention, manual correction and Excel export.
- [ ] Implement task creation/list/public task lookup with public IDs and QR payload data.
- [ ] Implement the ordered check-in pipeline and transaction/idempotency behavior.
- [ ] Implement dynamic results including `present`, `absent`, `unregistered`, `consent_missing`, `template_unavailable`, `recognition_failed`, `excused` and `revoked`.
- [ ] Implement manual adjustment as append-only audit data.
- [ ] Implement `.xlsx` export with formula-injection protection.
- [ ] Run `pytest -q tests/test_tasks.py tests/test_checkin.py tests/test_results.py tests/test_export.py`.
- [ ] Commit Task 3.

### Task 4: Privacy, Audit, Operations, Documentation and Full Verification

**Files:**
- Create: `app/routes/privacy.py`, `app/audit.py`
- Create: `tests/test_privacy.py`, `tests/test_audit.py`, `tests/test_integration.py`
- Create: `README.md`, `docs/API.md`, `docs/DEPLOYMENT.md`, `Dockerfile`, `compose.yaml`, `wsgi.py`
- Create: `.github/workflows/backend-ci.yml`
- Modify: `pyproject.toml` to configure explicit package discovery so untracked workspace assets cannot break installation.
- Modify: all modules required by failures

**Interfaces:**
- `write_audit(event_type, actor_id, resource_type, resource_id, result, request_id, detail=None)`
- `revoke_consent_and_delete(student_id) -> None`
- `/api/v1/privacy/requests` and `/api/v1/privacy/requests/<id>` for deletion workflow

- [ ] Write failing tests for template deletion within policy, consent withdrawal, audit redaction, teacher access boundaries, health endpoint and full registration-to-export integration.
- [ ] Implement privacy request and deletion services.
- [ ] Implement request-ID middleware, safe logging and audit routes.
- [ ] Add production WSGI entrypoint, environment configuration, Docker deployment and API documentation.
- [ ] Configure Python 3.12 GitHub Actions CI to install the package and test dependencies, run `python -m compileall -q app`, and run the full pytest suite on pushes and pull requests.
- [ ] Run `pytest -q`.
- [ ] Run a smoke test with the mock face engine and seeded demo data.
- [ ] Commit Task 4.

## Review Gates

- [ ] Review Task 1 diff against spec; fix all Critical/Important findings.
- [ ] Review Task 2 diff against spec; fix all Critical/Important findings.
- [ ] Review Task 3 diff against spec; fix all Critical/Important findings.
- [ ] Review Task 4 and full repository diff; fix all Critical/Important findings.
- [ ] Verify no sensitive test artifacts are tracked.
- [ ] Summarize all subagent work and final verification to the user.
