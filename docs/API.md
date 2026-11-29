# Backend API and Teacher Web Routes

This document covers every API and teacher-page route delivered for the teacher
Web milestone. T04 student lifecycle actions are implemented. T11 configurable
privacy settings are not implemented and have no API or page controls in this
milestone.

## Common conventions

All JSON APIs use the `/api/v1` prefix and the unified response envelope:

```json
{
  "code": 0,
  "message": "ok",
  "data": {},
  "request_id": "correlation-id"
}
```

- `code=0` means success. HTTP status describes the protocol result and `code`
  describes the business result.
- Clients may send `X-Request-ID` with 1-64 characters from `A-Z`, `a-z`, `0-9`,
  `.`, `_`, or `-`. Invalid values are replaced with a generated safe ID.
- JSON timestamps are UTC ISO 8601 values ending in `Z`. Teacher pages and
  XLSX exports display them in `Asia/Shanghai`.
- JSON mutations use `Content-Type: application/json`. The XLSX and image
  uploads use `multipart/form-data`.
- A teacher mutation requires the teacher Session cookie and `X-CSRF-Token`.
  Obtain the token from `GET /api/v1/auth/csrf`; login itself also requires it.
- Student endpoints use the WeChat-backed student Session and never accept a
  client-supplied student ID as authorization.
- A teacher whose password change is mandatory may call only `auth/me`,
  `auth/change-password`, and `auth/logout`; other APIs return `10003`.
- Cross-teacher resources and resources outside a teacher's class scope return
  `10004` rather than revealing whether they exist.
- Reasons and course names are trimmed. Required reasons must be non-empty and
  at most 120 characters. The client shows a second confirmation for destructive
  or state-changing actions.

## Route inventory

| Method | Path | Authorization | Request body |
|---|---|---|---|
| GET | `/api/v1/health` | Public | None |
| GET | `/api/v1/auth/csrf` | Session | None |
| POST | `/api/v1/auth/login` | CSRF | JSON `username`, `password` |
| POST | `/api/v1/auth/logout` | Teacher + CSRF | None |
| GET | `/api/v1/auth/me` | Teacher | None |
| POST | `/api/v1/auth/change-password` | Teacher + CSRF | JSON `current_password`, `new_password` |
| GET | `/api/v1/classes` | Teacher | None |
| POST | `/api/v1/classes` | Teacher + CSRF | JSON `class_code`, `name` |
| GET | `/api/v1/classes/<class_id>/roster` | Teacher owner | None |
| POST | `/api/v1/classes/<class_id>/roster/students` | Teacher owner + CSRF | JSON `student_no`, `name` |
| PATCH | `/api/v1/classes/<class_id>/roster/students/<student_id>` | Teacher owner + CSRF | JSON `name` |
| POST | `/api/v1/classes/<class_id>/roster/import` | Teacher owner + CSRF | multipart `file` (`.xlsx`) |
| GET | `/api/v1/classes/<class_id>/students/<student_id>` | Teacher owner | None |
| POST | `/api/v1/classes/<class_id>/students/<student_id>/unbind` | Teacher owner + CSRF | JSON `reason` |
| POST | `/api/v1/classes/<class_id>/students/<student_id>/templates/activate` | Teacher owner + CSRF | JSON `template_id`, `reason` |
| POST | `/api/v1/classes/<class_id>/students/<student_id>/templates/deactivate` | Teacher owner + CSRF | JSON `template_id`, `reason` |
| POST | `/api/v1/classes/<class_id>/students/<student_id>/re-enrollment` | Teacher owner + CSRF | JSON `reason` |
| POST | `/api/v1/enrollment-tokens` | Teacher | JSON `student_id` or `student_no` |
| POST | `/api/v1/student/session` | Student | JSON `code` |
| GET | `/api/v1/student/session` | Student | None |
| POST | `/api/v1/student/bind` | WeChat session | JSON `token` |
| GET | `/api/v1/student/me` | Bound student | None |
| GET | `/api/v1/student/consent` | Bound student | None |
| POST | `/api/v1/student/consent` | Bound student | JSON `notice_version`, `accepted=true` |
| POST | `/api/v1/student/consent/revoke` | Bound student | None |
| POST | `/api/v1/faces/enroll` | Bound student | multipart `image`, optional `enrollment_token` |
| GET | `/api/v1/tasks` | Teacher | None |
| POST | `/api/v1/tasks` | Teacher + CSRF | JSON `class_id`, `course_name`, `start_at`, `end_at` |
| POST | `/api/v1/tasks/<task_id>/end` | Teacher owner + CSRF | JSON `reason` |
| POST | `/api/v1/tasks/<task_id>/cancel` | Teacher owner + CSRF | JSON `reason` |
| GET | `/api/v1/tasks/<public_id>` | Bound student | None |
| POST | `/api/v1/checkin` | Bound student | multipart `public_id`, `image`; header `Idempotency-Key` |
| GET | `/api/v1/tasks/<task_id>/attendance` | Teacher owner | None |
| POST | `/api/v1/tasks/<task_id>/students/<student_id>/adjust` | Teacher owner + CSRF | JSON `target_status`, `reason` |
| GET | `/api/v1/tasks/<task_id>/export` | Teacher owner | None |
| GET | `/api/v1/audit` | Teacher | None |
| GET | `/api/v1/audit/events` | Teacher | None |
| POST | `/api/v1/privacy/requests` | Student or deleted-student session | JSON `reason` is optional |
| GET | `/api/v1/privacy/requests` | Student or teacher | None |
| GET | `/api/v1/privacy/requests/<request_id>` | Student or teacher scope | None |

## Health

### `GET /api/v1/health`

Checks database/schema readiness and face-model configuration without exposing
paths, keys, or credentials.

```json
{
  "status": "healthy",
  "checked_at": "2026-11-29T08:00:00Z",
  "checks": {
    "database": {
      "status": "ok",
      "schema": {
        "status": "ok",
        "missing_table_count": 0,
        "missing_column_count": 0
      }
    },
    "face_model": {
      "engine": "mobilenet",
      "configured": true,
      "status": "configured",
      "runtime_available": true,
      "weights": "configured"
    }
  }
}
```

- `healthy`: database/schema is ready and the configured model is usable.
- `degraded`: database is ready but the face model cannot serve inference.
- `unavailable`: database or schema readiness failed; HTTP `503`, code `50001`.

## Teacher authentication

### `GET /api/v1/auth/csrf`

Creates or returns the Session CSRF token:

```json
{"csrf_token": "session-csrf-token"}
```

### `POST /api/v1/auth/login`

Body:

```json
{"username": "teacher", "password": "current-password"}
```

Success returns the teacher ID, username, and `must_change_password`. Five failed
attempts lock the account for ten minutes and return code `40002`, HTTP `429`.
Missing fields return `10001`; invalid credentials return `10002`, HTTP `401`.

### `POST /api/v1/auth/logout`

Clears the teacher Session. Requires the current CSRF token.

### `GET /api/v1/auth/me`

Returns the authenticated teacher identity and mandatory-password-change flag.

### `POST /api/v1/auth/change-password`

Body:

```json
{
  "current_password": "current-password",
  "new_password": "a-new-password-with-12-chars"
}
```

The new password must contain at least 12 characters and differ from the current
password. Invalid input returns `10001`; an incorrect current password returns
`10002`.

## Classes and roster

### `GET /api/v1/classes`

Lists classes owned by the authenticated teacher, newest first.

### `POST /api/v1/classes`

Body:

```json
{"class_code": "SE-2026-01", "name": "软件工程 1 班"}
```

Both values are required. `class_code` is globally unique; a duplicate returns
`10001`, HTTP `409`.

### `GET /api/v1/classes/<class_id>/roster`

Returns the active roster owned by the teacher. Each row includes:

```json
{
  "student_id": 12,
  "student_no": "2550307103",
  "name": "陈思远",
  "status": "active",
  "bound": false,
  "consent_granted": false,
  "template_status": null,
  "active_template_count": 0,
  "model_version": null
}
```

The summary fields avoid one student-detail request per table row. Template
fields are metadata only; no biometric content is returned.

### `POST /api/v1/classes/<class_id>/roster/students`

Body:

```json
{"student_no": "2550307103", "name": "陈思远"}
```

Adds one student to the active, teacher-owned class. Student numbers are stable
and globally unique. A different existing name for the same student number, an
inactive student, or an existing active membership returns `10001`, HTTP `409`.
The success transaction writes `roster.student_added`.

### `PATCH /api/v1/classes/<class_id>/roster/students/<student_id>`

Body:

```json
{"name": "陈思远"}
```

Only the display name changes; the student number and membership do not. A
missing membership returns `10004`, HTTP `404`. Success writes
`roster.student_updated`.

### `POST /api/v1/classes/<class_id>/roster/import`

Multipart field `file` must be an `.xlsx` workbook. The active sheet's first row
must contain headers `学号` and `姓名`; extra columns are ignored.

- An existing active membership is skipped and counted in `skipped`.
- An existing inactive membership is reactivated (`is_active=true` and
  `inactive_at=null`) and counted in `imported`.
- A student without an existing membership is added and counted in `imported`.
- A different existing name for a student number fails the request.
- Duplicate student numbers within the file fail the request.
- Validation errors preserve the previous roster.

Success:

```json
{"imported": 2, "skipped": 0, "class_id": 7}
```

Unsupported, unreadable, header-invalid, or row-invalid files return `10001`.
Ownership/class errors return `10004`.

## T04 student detail and lifecycle

T04 is implemented as a drawer on `/admin/classes`. All mutation routes below
require the teacher Session, ownership of the active class and student
membership, and `X-CSRF-Token`.

### `GET /api/v1/classes/<class_id>/students/<student_id>`

Returns teacher-visible metadata:

```json
{
  "student_id": 12,
  "student_no": "2550307103",
  "name": "陈思远",
  "classes": [{"id": 7, "class_code": "SE-2026-01", "name": "软件工程 1 班"}],
  "binding": {"bound": true},
  "consent": {"granted": true, "notice_version": "2026-11-28-v1"},
  "templates": [
    {
      "id": 4,
      "status": "active",
      "model_version": "mock-v1",
      "sample_no": 1,
      "created_at": "2026-11-29T08:00:00Z"
    }
  ],
  "timeline": [
    {
      "event_type": "faces.template_activated",
      "result": "success",
      "created_at": "2026-11-29T08:00:00Z"
    }
  ]
}
```

Timeline entries are limited to 50, newest first, and contain only event type,
result, and timestamp. They are restricted to the student's own events or the
current teacher's events. Raw images, encrypted blobs, nonces, tags, and feature
vectors are never returned.

### `POST /api/v1/classes/<class_id>/students/<student_id>/unbind`

Body:

```json
{"reason": "学生转班，需重新绑定"}
```

Deletes the WeChat identity and unused enrollment tokens, deactivates active face
templates, and writes `student.binding_removed` in the same transaction.

### `POST /api/v1/classes/<class_id>/students/<student_id>/templates/activate`

Body:

```json
{"template_id": 4, "reason": "教师复核后恢复模板"}
```

Activation requires current valid consent and a template whose model version is
compatible with `FACE_MODEL_VERSION`. No consent returns `30006`; an incompatible
or missing template returns `30004` or `10004`. Activating a currently inactive
template when three active templates already use the current model version
returns HTTP `409` with `30004`; no existing template or audit row is deleted.
Success writes `faces.template_activated`.

### `POST /api/v1/classes/<class_id>/students/<student_id>/templates/deactivate`

Body:

```json
{"template_id": 4, "reason": "暂停自动考勤"}
```

Success writes `faces.template_deactivated`.

### `POST /api/v1/classes/<class_id>/students/<student_id>/re-enrollment`

Body:

```json
{"reason": "模型升级，需要重新采集"}
```

Deactivates active templates, deletes unused enrollment tokens, and returns a new
one-time enrollment token in the same transaction. The raw token is returned only
in this response and the response is sent with `Cache-Control: no-store`.
Success writes `student.re_enrollment_requested`.

For all four lifecycle mutations, missing/blank reasons or reasons longer than
120 characters return:

```json
{
  "code": 10001,
  "message": "原因不能为空且不超过 120 字",
  "data": null,
  "request_id": "..."
}
```

with HTTP `400`.

## One-time enrollment tokens

### `POST /api/v1/enrollment-tokens`

Body must identify a student in an active teacher-owned class:

```json
{"student_id": 12}
```

`student_no` may be used instead:

```json
{"student_no": "2550307103"}
```

Success returns:

```json
{
  "student_id": 12,
  "token": "one-time-raw-token-shown-once",
  "expires_at": "2026-11-29T08:10:00Z"
}
```

Only a keyed hash is stored. The token is single-use and expires according to
`ENROLLMENT_TOKEN_TTL_SECONDS`. Issuance writes `enrollment.token_issued` and
does not place the raw token in audit detail. Because the response contains the
raw bearer token, it is sent with `Cache-Control: no-store`. `expires_at` remains
an explicit UTC API timestamp; the teacher UI renders it in `Asia/Shanghai`.

## Student session, binding, and consent

### `POST /api/v1/student/session`

Body:

```json
{"code": "wechat-login-code"}
```

Exchanges a WeChat login code and returns `bound` plus the bound student or
`{"bound": false}`. WeChat failures return `40001`.

### `GET /api/v1/student/session`

Returns the current binding state and, when bound, the student's active classes.

### `POST /api/v1/student/bind`

Body:

```json
{"token": "one-time-raw-token"}
```

Binds the current WeChat session to the token's roster identity. Invalid or
expired tokens return `40004`; an existing WeChat/student binding returns
`40005`.

### `GET /api/v1/student/me`

Returns the bound student's stable number, name, and active classes.

### `GET /api/v1/student/consent`

Returns the configured notice version, current grant state, and `granted_at`.

### `POST /api/v1/student/consent`

Body:

```json
{"notice_version": "2026-11-28-v1", "accepted": true}
```

The notice version must equal `CONSENT_NOTICE_VERSION`; consent must be explicitly
`true`. Success writes `privacy.consent_granted`.

### `POST /api/v1/student/consent/revoke`

Withdraws active consent and immediately revokes all non-deleted templates. The
student identity remains bound so the student may submit a deletion request.
Success writes `privacy.consent_revoked`.

## Face enrollment

### `POST /api/v1/faces/enroll`

Multipart fields:

- `image`: JPEG or PNG, at most 5 MiB and 4096 pixels on either dimension;
- `enrollment_token`: required after any prior template exists.

The student must have current consent. The server stores only an AES-256-GCM
encrypted normalized 128-dimensional embedding with a random nonce and
authenticated metadata. It returns template metadata, never an image, embedding,
nonce, tag, or ciphertext. Re-enrollment supersedes prior active templates in the
same transaction and creates one current active template, so the three-template
current-model cap is never exceeded and superseded rows remain as history.
Success writes `faces.template_activated`.

Relevant failures include `40001` for an invalid/oversized image, `40006` for
missing consent, `40007` for a missing/invalid re-enrollment token, `40008` for
face validation, and `40009` when the model is unavailable.

## Attendance tasks

### `GET /api/v1/tasks`

Lists tasks owned by the teacher, newest first. Each task includes its random
`public_id`, class, course, UTC start/end, derived state, and QR payload.

### `POST /api/v1/tasks`

Body:

```json
{
  "class_id": 7,
  "course_name": "软件工程",
  "start_at": "2026-11-29T09:00:00+08:00",
  "end_at": "2026-11-29T10:30:00+08:00"
}
```

`class_id` must identify an active teacher-owned class. `course_name` is required
and at most 120 characters. Both datetimes must include an offset, are normalized
to UTC, and require `start_at < end_at`. Invalid input returns `10001`; unavailable
class scope returns `10004`. The public task ID is generated on the server.

### `POST /api/v1/tasks/<task_id>/end`

Body:

```json
{"reason": "课堂提前结束"}
```

Sets `closed_at` to server UTC time. A cancelled task returns `20003`; an already
closed task is idempotent. Success writes `attendance.task_ended` in the same
transaction as the lifecycle change.

### `POST /api/v1/tasks/<task_id>/cancel`

Body:

```json
{"reason": "课程取消"}
```

Sets `cancelled_at` to server UTC time. Repeated cancellation returns `20003`.
Success writes `attendance.task_cancelled` in the same transaction.

Ending and cancelling require a trimmed, non-empty reason of at most 120
characters. Missing reasons or reasons longer than 120 characters return `10001`.
Neither closed nor cancelled tasks can be reopened or accept new check-ins.

### `GET /api/v1/tasks/<public_id>`

Student-only lookup by random public ID. Returns task metadata, class name,
remaining seconds, derived state, `my_status`, and `can_check_in`. Roster
membership and server-derived state remain authoritative.

## Check-in

### `POST /api/v1/checkin`

Multipart fields:

- `public_id`;
- `image`: JPEG or PNG, at most 5 MiB and 4096 pixels on either dimension.

Required header: `Idempotency-Key`, 1-64 characters.

The observable route/service precedence is:

1. student Session;
2. non-empty `public_id`, a present `Idempotency-Key` of at most 64 characters,
   and a present non-empty `image` upload;
3. task existence by `public_id`;
4. a completed idempotency result for the same task, student, and key is
   returned; an unexpired pending request is waited on;
5. server-derived task state;
6. an existing successful attendance record for the same task and student is
   returned for a new key as `20005` with `duplicate=true`;
7. active roster membership for a new successful match;
8. current consent for a new successful match;
9. image content safety, including format, size, and dimensions;
10. face-model configuration and availability;
11. at least one active template compatible with the model;
12. idempotency claim, template decryption, face match, and transactional write.

The request-shape checks in step 2 occur before task lookup. A terminal
idempotency result in step 4 is replayed before task state, roster, consent,
image, model, or template checks are repeated, so the same key returns the
original result even if the task has since closed. A different concurrent request
may return `20006` while the original is still processing. Image content
validation in step 9 occurs before model and template checks: an invalid image
therefore returns `40001` before an unavailable model or missing compatible
template. A new key also returns the unique existing successful record after task
state validation but before roster, consent, template, or face-processing checks,
so later consent revocation or membership/template changes do not turn an earlier
success into a precondition error. Successful check-in writes
`attendance.checkin`; failed image validation and recognition attempts retain
only attempt metadata, never the image.

## Results, corrections, and export

### `GET /api/v1/tasks/<task_id>/attendance`

Teacher-only result view. Its task-time roster snapshot rule includes every
currently active membership plus every membership that became inactive after the
task was created. It excludes memberships that were already inactive at task
creation (`inactive_at <= task.created_at`). This keeps students removed after
the task in its results; changes made after task creation can still affect the
currently active part of the row set.

The response returns summary counts for:

- `present`
- `absent`
- `unregistered`
- `consent_missing`
- `template_unavailable`
- `recognition_failed`
- `excused`
- `revoked`

The teacher-owned task is required. Viewing results writes
`attendance.results_viewed` with a row count only.

### `POST /api/v1/tasks/<task_id>/students/<student_id>/adjust`

Body:

```json
{
  "target_status": "present",
  "reason": "网络异常，现场核验后补签"
}
```

Allowed target statuses are exactly `present`, `absent`, `excused`, and
`revoked`.

The correction reason rule is strict: after trimming, it must be non-empty and no
more than 120 characters. A missing reason returns `10001` with
`调整原因不能为空`; a reason longer than 120 characters returns `10001` with
`调整原因不能超过 120 个字符`. An invalid target returns `10001`. The task and
student must remain in the teacher's active roster scope or the response is
`10004`.

Manual correction uses the same task-time roster rule as results: active
membership plus membership that became inactive only after task creation.
Membership inactive at or before task creation is rejected as `10004`.
Corrections are append-only `manual_adjustment` rows. The original attendance
fact and timestamp are retained. Success writes `attendance.adjust` with old/new
status, student ID, and the redacted reason.

### `GET /api/v1/tasks/<task_id>/export`

Teacher-only XLSX download. The workbook is generated server-side from the same
task-time roster rows as the results page. It contains one header row
and one data row per included student; it does not contain summary or tally rows.
Filenames contain the task ID and public ID. User-controlled text is written as
plain text to prevent spreadsheet formula injection. Downloading writes
`attendance.exported`.

## Audit

### `GET /api/v1/audit` and `GET /api/v1/audit/events`

Both routes return the same teacher-scoped audit list. Results are limited to the
teacher's own actions and resources in the teacher's tasks, roster students, or
privacy requests for those students.

Optional query parameters:

| Parameter | Rule |
|---|---|
| `event_type` | Exact event-type match |
| `limit` | Integer 1-500; default 100 |
| `q` | Case-insensitive substring search across event type, actor ID, resource type, resource ID, and stored detail |
| `start_at` | Inclusive UTC lower boundary; must include an offset |
| `end_at` | Inclusive UTC upper boundary; must include an offset |
| `actor_id` | Exact actor identifier match within the visible scope |

`start_at` may not be later than `end_at`. Invalid dates, a naive date without an
offset, or an invalid range return `10001`. The `/admin/audit` page converts local
`datetime-local` filters to explicit ISO timestamps before calling the API.

Audit details are redacted at write time and again at read time. Responses may
contain IDs, result, request ID, UTC timestamp, and safe detail only. Images,
base64, embeddings, encrypted material, passwords, cookies, credentials, and
tokens are excluded.

## Privacy requests

### `POST /api/v1/privacy/requests`

Student or previously deleted-student Session. Optional body:

```json
{"reason": "不再使用人脸考勤"}
```

The operation is idempotent for the current deletion state. It revokes current
consent, deletes encrypted face-template rows, identity bindings, enrollment
tokens, and active memberships, and anonymizes the student number/name. Historical
attendance records, attempts, corrections, and idempotency rows remain linked to
the anonymized student to preserve attendance facts and referential integrity.

The completed response includes request status and deletion counts:

```json
{
  "id": 3,
  "student_id": 12,
  "request_type": "deletion",
  "status": "completed",
  "templates_deleted": 1,
  "consent_revoked": 1,
  "identities_deleted": 1,
  "enrollment_tokens_deleted": 2,
  "requested_at": "2026-11-29T08:00:00Z",
  "completed_at": "2026-11-29T08:00:01Z"
}
```

Deletion writes `privacy.consent_revoked`, `privacy.templates_deleted`, and
`privacy.identity_deleted` with counts only.

### `GET /api/v1/privacy/requests`

- A student or previously deleted-student Session sees only their own requests.
- A teacher sees requests for students in the teacher's classes.

### `GET /api/v1/privacy/requests/<request_id>`

Students may read only their own request. Teachers may read only requests for
students in their class scope. Other resources return `10004`.

T11 configurable privacy settings and retention/deadline enforcement are not part
of this API. `/admin/audit` exposes existing deletion-request visibility only.

## Audit event inventory

| Event type | Producer | Safe detail |
|---|---|---|
| `roster.student_added` | Add roster student | `class_id` |
| `roster.student_updated` | Edit roster name | `class_id` |
| `enrollment.token_issued` | Issue one-time token | `expires_seconds` |
| `privacy.consent_granted` | Student grants consent | `notice_version` |
| `privacy.consent_revoked` | Student or deletion flow revokes consent | Consent/template counts |
| `faces.template_activated` | Student enrollment or teacher activation | Model/template metadata and reason where applicable |
| `faces.template_deactivated` | Teacher deactivates template | Student/class, reason, model version |
| `student.binding_removed` | Teacher unbinds identity | Student/class, reason |
| `student.re_enrollment_requested` | Teacher requests re-enrollment | Student/class, reason |
| `attendance.task_ended` | Teacher ends task | Reason |
| `attendance.task_cancelled` | Teacher cancels task | Reason |
| `attendance.checkin` | Successful student check-in | Status, similarity, model version |
| `attendance.results_viewed` | Teacher opens results | `row_count` |
| `attendance.adjust` | Teacher changes result | Student, old/new status, reason |
| `attendance.exported` | Teacher downloads XLSX | `format=xlsx` |
| `privacy.templates_deleted` | Privacy deletion | Template count |
| `privacy.identity_deleted` | Privacy deletion | Identity/token/membership counts |

## Teacher page routes

All operational pages require a valid teacher Session. Unauthenticated page
requests redirect to `/admin/login`; a mandatory password change redirects to
`/admin/change-password`. Page responses use `Cache-Control: no-store`.

| Method | Path | Content |
|---|---|---|
| GET | `/admin/login` | T01 login page |
| GET | `/admin/change-password` | Mandatory password rotation |
| GET | `/admin` | T02 task overview |
| GET | `/admin/tasks` | Complete teacher-owned task index |
| GET | `/admin/classes` | T03/T04 class roster and student drawer |
| GET | `/admin/classes/import` | T09 XLSX roster import |
| GET | `/admin/tasks/new` | T05 task creation |
| GET | `/admin/tasks/<task_id>` | T06/T07 results and correction |
| GET | `/admin/tasks/<task_id>/qrcode` | T08 server-generated SVG QR |
| GET | `/admin/audit` | T10 audit and privacy-request visibility |

The page shell exposes only the CSRF token and non-secret page identifiers in
HTML/meta/data attributes. JavaScript uses same-origin `/api/v1` requests for live
data and mutations. The static modules are served from
`/static/admin/app.css`, `/static/admin/app.js`, `/static/admin/dashboard.js`,
`/static/admin/classes.js`, `/static/admin/tasks.js`, and
`/static/admin/audit.js`. All teacher page templates and JavaScript modules are
checked for presence by CI. The task index lists every teacher-owned task rather
than redirecting to the six-item dashboard slice.

## Common business codes

| Code | Meaning |
|---:|---|
| `0` | Success |
| `10001` | Invalid parameters, body, time range, or 120-character reason |
| `10002` | Authentication required, expired, or invalid credentials |
| `10003` | Permission, mandatory-password-change, or CSRF failure |
| `10004` | Not found or outside the current owner's scope |
| `20001`-`20006` | Task/check-in state or duplicate/processing condition |
| `30004`-`30006` | Template, match, or consent condition |
| `40001`-`40009` | Image/upload, login-limit, WeChat, enrollment-token, or face-service condition |
| `50001` | Service dependency unavailable |
| `50002` | Internal server error |
