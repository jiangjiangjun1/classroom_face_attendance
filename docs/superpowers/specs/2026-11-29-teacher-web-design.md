# Teacher Web PRD-Aligned Design

## Status

Draft scope for user review on 2026-11-29.

The teacher Web milestone precedes the student WeChat mini-program and the
remaining model/operations work. It must satisfy the teacher-facing P0
requirements from PRD V1.0 without representing unfinished student-side or
model capabilities as complete.

## Sources of Truth

- PRD: `/Users/jiangjiang/Documents/Codex/2026-11-09/zhe/outputs/课堂人脸考勤系统PRD_V1.0.md`
- Approved UI specification:
  `/Users/jiangjiang/Documents/Codex/2026-11-09/zhe/outputs/课堂人脸考勤系统UI页面与组件规格.md`
- Approved Figma:
  `https://www.figma.com/design/afYskZnK38FBR6wkC1eKJw`
- Current backend:
  `/Users/jiangjiang/Documents/GitHub/classroom_face_attendance`

The PRD is binding where the task-book summary is narrower. The approved Figma
controls visual composition but does not authorize fake controls for backend
behavior that does not exist.

## Goal

Deliver a runnable Flask-rendered teacher Web application that covers the
teacher P0 flow:

1. Teacher login and mandatory password change.
2. Class selection and roster import/editing.
3. Student binding and template visibility.
4. One-time enrollment-token issuance.
5. Task creation, end and cancellation.
6. Result query with every imported student represented.
7. Manual present, absent, excused and revoked corrections.
8. XLSX export and task QR code.
9. Audit and privacy-request visibility.

The implementation must reuse existing Session, CSRF, ownership checks, audit
records, attendance services and exported business codes.

## Scope

### Teacher pages

| Route | UI source | Requirement |
|---|---|---|
| `/admin/login` | T01 | `AUTH-01`; login, lockout feedback, mandatory password change |
| `/admin/change-password` | T01 security state | Forced password rotation before operational pages |
| `/admin` | T02 | Task overview and teacher-owned task list |
| `/admin/classes` | T03 | Class list, roster, binding/template state, token issuance, add/edit student |
| `/admin/classes/import` | T09 | XLSX upload, target class, validation feedback |
| `/admin/tasks/new` | T05 | Task creation and basic publication summary |
| `/admin/tasks/<int:task_id>` | T06/T07 | Full-roster results, filters, correction modal, end/cancel task |
| `/admin/tasks/<int:task_id>/qrcode` | T08 | Server-generated QR, task summary, copy/print |
| `/admin/audit` | T10 | Teacher-scoped audit and privacy-request records |

### T04 student detail drawer

T04 is included in this milestone because PRD `ENR-03` and the identity workflow
require teacher-visible student state and teacher actions. The drawer is opened
from T03 and contains:

- read-only student number, name, classes and binding state;
- consent status without biometric contents;
- current template status, count and model version;
- an audit-derived timeline;
- activate/deactivate template actions with mandatory reason;
- request re-enrollment with mandatory reason and a one-time token;
- unbind WeChat identity with mandatory reason and explicit confirmation.

Teachers never see raw images, encrypted blobs, nonces, tags or feature vectors.

### Deferred: T11 privacy settings

T11 remains a recorded future requirement. Its configurable retention values,
scope and enforcement model are not defined by PRD V1.0. This milestone does not
render non-functional settings controls.

The current privacy deletion requests are visible in `/admin/audit`; PRD privacy
processing is therefore observable even while configurable T11 settings remain
deferred.

## Backend Gap Closure

The following APIs are added before or alongside the page that consumes them.
All mutation routes require teacher Session authentication and CSRF.

### Roster and student lifecycle

- `POST /api/v1/classes/<class_id>/roster/students`
  - Input: `student_no`, `name`.
  - Adds one student to the owned active class with import-equivalent
    uniqueness and name-conflict rules.
- `PATCH /api/v1/classes/<class_id>/roster/students/<student_id>`
  - Input: `name`.
  - Edits only the teacher-visible name. Student numbers remain stable external
    identity keys.
- `GET /api/v1/classes/<class_id>/roster` is extended with `bound`,
  `consent_granted`, `template_status`, `active_template_count` and
  `model_version` so a 60-student roster does not require one detail request per
  row.
- `GET /api/v1/classes/<class_id>/students/<student_id>`
  - Returns binding, consent, template metadata, current model version and a
    redacted audit timeline.
- `POST /api/v1/classes/<class_id>/students/<student_id>/unbind`
  - Requires `reason`.
  - Deletes the WeChat identity and unused enrollment tokens, deactivates active
    templates, and writes an audit event in one transaction.
- `POST /api/v1/classes/<class_id>/students/<student_id>/templates/activate`
  - Requires current consent, a compatible template and `reason`.
- `POST /api/v1/classes/<class_id>/students/<student_id>/templates/deactivate`
  - Requires `reason`.
- `POST /api/v1/classes/<class_id>/students/<student_id>/re-enrollment`
  - Requires `reason`.
  - Deactivates current active templates and returns a new one-time enrollment
    token; the mutation and audit record are committed atomically.

### Task lifecycle

- `POST /api/v1/tasks/<task_id>/end`
  - Teacher-owned task only.
  - Sets an explicit `closed_at = utcnow()`.
  - A closed task cannot reopen or accept new check-ins.
- `POST /api/v1/tasks/<task_id>/cancel`
  - Teacher-owned task only.
  - Sets `cancelled_at = utcnow()`.
  - A cancelled task cannot reopen or accept new check-ins.

`AttendanceTask.closed_at` is added with a versioned SQLite migration. The state
derivation order is cancelled, explicitly closed, scheduled, open, time-closed.

Every lifecycle mutation writes a redacted audit event in the same transaction.

### Audit filters

`GET /api/v1/audit` and `/api/v1/audit/events` gain optional:

- `q`: search in event type, actor ID, resource type, resource ID and safe detail;
- `start_at` and `end_at`: offset-aware UTC boundaries;
- `actor_id`: exact teacher/student/system actor identifier.

The existing `event_type`, ownership scope and `limit` remain enforced. Invalid
dates return `10001`.

## Page Architecture

Use a dedicated `web` Blueprint for `/admin` routes and Jinja templates. Jinja
provides the authenticated page shell and stable navigation. Browser JavaScript
calls the existing `/api/v1` JSON endpoints for live data and mutations rather
than duplicating business rules inside templates.

The architecture intentionally avoids a Node build chain:

```text
Browser
  -> /admin Jinja page shell
  -> /api/v1 JSON endpoints using Session + CSRF
  -> existing Flask services and SQLAlchemy transaction boundary
```

Static assets:

- `app/templates/admin/base.html`
- `app/templates/admin/login.html`
- page-specific templates;
- `app/static/admin/app.css`
- `app/static/admin/app.js`
- inline SVG icons or local assets only; no external CDN.

The CSS uses the approved Navy, Teal, Muted, Background and status tokens.
Desktop layout targets a 1440px canvas and remains usable without horizontal
overflow at 1280px. The fixed sidebar is 238px and the top bar is 72px.

## Client Data Flow

1. Flask checks the teacher Session.
2. Unauthenticated page requests redirect to `/admin/login`; API requests keep
   the existing JSON `10002` response.
3. A teacher marked `must_change_password=true` is redirected to the password
   change flow before any operational page.
4. Templates expose the CSRF token in a meta element and page identifiers in
   data attributes only; they do not embed biometric data or secrets.
5. JavaScript performs same-origin API calls with credentials and CSRF header.
6. The server remains authoritative for time, ownership, roster membership,
   uniqueness and audit.
7. All UTC API times render in `Asia/Shanghai`; date filters send explicit
   offset-aware values.

The `/admin` overview is a read-only server adapter over the existing task and
attendance services. It computes current-week task/student metrics and the most
recent six task attendance rates before rendering; it does not introduce a new
public JSON contract or duplicate attendance status rules.

## UI Behavior

- Login has pending, invalid-credential, locked and mandatory-change states.
- Tables have loading, empty, error and populated states.
- Import failures preserve the previous roster and display the failing row or
  file-level reason.
- Task creation validates end time after start time before submission.
- Results show all `RESULT-01` statuses with text plus color.
- Correction and state-changing dialogs require a reason and a second confirm.
- Export downloads the server workbook without client-side reconstruction.
- QR routes render from the server-generated `public_id` payload.
- Audit details remain redacted and never include images, tokens or embeddings.
- Buttons without a completed backend capability are absent, not disabled mock
  controls.

## Error Handling

The browser reads the existing unified `{code, message, data, request_id}`
envelope:

- `10002`: redirect the page to login after showing session expiry.
- `10003`: preserve form input and explain insufficient permission or CSRF.
- `10004`: show a not-found/empty state and refresh ownership-scoped data.
- `20001`-`20006`: render the task-specific state, duplicate or retry message.
- `30004`-`30006`: render student template/consent action guidance.
- `40001`-`40009`: render upload, login-limit or recognition-service guidance.
- `50001`/`50002`: render a retryable service error with `request_id`.

Unexpected client exceptions produce a visible generic error; raw exception text
is not displayed.

## Security and Privacy

- All pages and APIs remain teacher-owned and class/task scoped.
- No biometric plaintext enters template HTML, page JavaScript state or logs.
- Teacher template actions return metadata only.
- Reason text passes through existing audit redaction.
- Unbind, template state and task lifecycle changes are audited transactionally.
- Existing request-ID, safe logging, login rate limit and password-change rules
  remain unchanged.

## Testing

Strict TDD is required.

Backend tests:

- unauthorized and cross-teacher access for every new route;
- CSRF rejection for every mutation;
- add/edit roster conflicts;
- student detail redacts biometric fields;
- activate/deactivate/re-enrollment consent and model-version rules;
- unbind removes identity, prevents future access and audits once;
- explicit end/cancel state behavior and check-in rejection;
- migration and fresh-schema health coverage.

Web tests:

- unauthenticated `/admin` redirects to login;
- mandatory password change blocks operational pages;
- every implemented page renders its expected title, navigation and state root;
- login, upload, result, correction and export controls call the documented API;
- T04, T05-T10 required states are represented;
- unsupported T11 controls are absent;
- no template embeds secret or biometric values.

Browser smoke:

- login with a seeded teacher;
- import a roster;
- create a task;
- open task details and QR;
- apply a correction;
- download an XLSX export;
- open audit records.

Final verification runs the complete pytest suite, compilation, sensitive-file
scan and remote CI.

## Acceptance Criteria

- A teacher can complete the PRD teacher P0 flow from login through export and
  audit without using Swagger, curl or direct database access.
- Every imported student appears in task results as present, absent,
  unregistered, consent-missing, template-unavailable, recognition-failed,
  excused or revoked.
- Teacher-only lifecycle actions are audited and survive page reload.
- No fabricated control represents deferred T11 behavior.
- Existing tests remain green and all new behavior has RED/GREEN evidence.

## Future Requirements Recorded

### T11 privacy settings

Implement after defining persistence and enforcement for retention duration,
post-withdrawal deletion deadline, raw-image policy, attendance retention,
download permissions, second confirmation and login limiting.

### Student mini-program

Implement student login/binding, consent, 2-3 photo registration, task check-in,
personal history and privacy management.

### Model and operations completion

Implement MTCNN detection/alignment, one shared enrollment/check-in preprocessing
pipeline, independent FAR/TAR/EER evaluation, and tested database backup/restore.

These future items must not be reported as complete during this milestone.
