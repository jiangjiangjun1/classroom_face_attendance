# Backend API

All endpoints use `/api/v1`, UTF-8 JSON, and the unified response envelope:

```json
{
  "code": 0,
  "message": "ok",
  "data": {},
  "request_id": "correlation-id"
}
```

`code=0` means success. HTTP status describes the protocol result and `code`
describes the business result. Clients may send `X-Request-ID`; the server echoes
a validated value or generates a safe replacement. API timestamps are UTC ISO
8601 values ending in `Z`. Excel timestamps are rendered in `Asia/Shanghai`.

Teacher mutation requests require a session cookie and `X-CSRF-Token`. Obtain the
token from `GET /api/v1/auth/csrf`, then send it with login and later writes.
Student endpoints use the WeChat-backed student session and do not accept a
client-supplied student ID.

## Health

### `GET /api/v1/health`

Returns database and model-configuration state without exposing paths, keys, or
credentials.

```json
{
  "status": "healthy",
  "checked_at": "2026-11-28T12:00:00Z",
  "checks": {
    "database": {"status": "ok"},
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

- `healthy`: database is reachable and the configured model is usable/configured.
- `degraded`: database is reachable, but model configuration cannot serve inference.
- `unavailable`: database readiness failed; HTTP status is `503` and code `50001`.

## Teacher authentication

| Method | Path | Purpose |
|---|---|---|
| `GET` | `/api/v1/auth/csrf` | Create or retrieve the session CSRF token. |
| `POST` | `/api/v1/auth/login` | Log in with `username` and `password`. |
| `POST` | `/api/v1/auth/logout` | Clear the teacher session. |
| `GET` | `/api/v1/auth/me` | Return the current teacher. |
| `POST` | `/api/v1/auth/change-password` | Change password using `current_password` and `new_password`. |

Five failed login attempts lock the account for ten minutes. A teacher marked
for mandatory password change may only call `me`, `change-password`, and logout.

## Classes and rosters

| Method | Path | Purpose |
|---|---|---|
| `GET` | `/api/v1/classes` | List classes owned by the authenticated teacher. |
| `POST` | `/api/v1/classes` | Create a class with `class_code` and `name`. |
| `GET` | `/api/v1/classes/<class_id>/roster` | List the active roster. |
| `POST` | `/api/v1/classes/<class_id>/roster/import` | Import `.xlsx` multipart field `file` with headers `学号` and `姓名`. |

Class and roster access is limited to the authenticated class owner.

## Student identity and consent

| Method | Path | Purpose |
|---|---|---|
| `POST` | `/api/v1/student/session` | Exchange a WeChat `code` for a student session. |
| `GET` | `/api/v1/student/session` | Return the current binding state. |
| `POST` | `/api/v1/student/bind` | Consume one-time `token` and bind the current WeChat identity. |
| `GET` | `/api/v1/student/me` | Return the bound student and active classes. |
| `GET` | `/api/v1/student/consent` | Return current notice version and consent state. |
| `POST` | `/api/v1/student/consent` | Grant consent using `notice_version` and `accepted=true`. |
| `POST` | `/api/v1/student/consent/revoke` | Withdraw current consent and immediately revoke templates. |

`granted_at` and `revoked_at` are explicit UTC timestamps. Consent withdrawal
keeps the student identity binding so the student can submit the separate
deletion request below.

### `POST /api/v1/enrollment-tokens`

Teacher-only. Accepts `student_id` or `student_no`. The target must be in one of
the teacher's active classes.

```json
{
  "student_id": 12,
  "token": "one-time-raw-token",
  "expires_at": "2026-11-28T12:10:00Z"
}
```

Only a keyed hash of the token is stored. It is single-use and expires according
to `ENROLLMENT_TOKEN_TTL_SECONDS`.

## Face enrollment

### `POST /api/v1/faces/enroll`

Student-only multipart endpoint. Requires current consent and field `image` as
JPEG or PNG, at most 5 MiB and 4096 pixels in either dimension. Re-enrollment
after any prior template requires `enrollment_token`.

The server stores only an AES-256-GCM-encrypted 128-dimensional normalized
embedding with a fresh nonce. No raw image, nonce/tag pair, or plaintext
embedding is returned.

## Attendance tasks

| Method | Path | Purpose |
|---|---|---|
| `GET` | `/api/v1/tasks` | List tasks owned by the teacher. |
| `POST` | `/api/v1/tasks` | Create `class_id`, `course_name`, `start_at`, and `end_at`. |
| `GET` | `/api/v1/tasks/<public_id>` | Student task lookup and personal status. |

Task input datetimes must include an offset and are stored as UTC. The state is
derived from server time: `start_at <= now < end_at` is open.

### `POST /api/v1/checkin`

Student multipart endpoint with fields `public_id` and `image`, plus required
`Idempotency-Key`. The ordered pipeline verifies task time, roster membership,
current consent, compatible active template, idempotency, image safety, and face
match before writing. Reusing a key returns the original terminal result.

### `GET /api/v1/tasks/<task_id>/attendance`

Teacher-only full-roster result view. Possible statuses are `present`, `absent`,
`unregistered`, `consent_missing`, `template_unavailable`,
`recognition_failed`, `excused`, and `revoked`. Summary counts always include
the complete active roster.

### `POST /api/v1/tasks/<task_id>/students/<student_id>/adjust`

Teacher-only append-only correction with `target_status` and non-empty `reason`.
Allowed targets are `present`, `absent`, `excused`, and `revoked`. Original
attendance facts and timestamps are not overwritten.

### `GET /api/v1/tasks/<task_id>/export`

Teacher-only XLSX download. User-controlled text is written as plain text to
prevent spreadsheet formula injection.

## Privacy requests

### `POST /api/v1/privacy/requests`

Student or previously deleted student session. Optional body:

```json
{"reason": "不再使用人脸考勤"}
```

The operation is idempotent for the current deletion state. Repeated calls return
the same completed request until new enrollable privacy data exists. It:

- revokes current consent;
- deletes all encrypted face-template rows;
- deletes WeChat identity bindings and enrollment tokens;
- anonymizes the student number and name;
- retains historical attendance records, corrections, attempts, and
  `attendance_idempotency` rows linked to the anonymized student;
- writes redacted audit evidence containing counts and result only.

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
  "requested_at": "2026-11-28T12:00:00Z",
  "completed_at": "2026-11-28T12:00:01Z"
}
```

### `GET /api/v1/privacy/requests`

- Student or previously deleted student session: list only that student's requests.
- Teacher session: list requests for students in the teacher's classes only.

### `GET /api/v1/privacy/requests/<request_id>`

Students may read only their own request. Teachers may read a request only when
the student belongs to one of their classes. Other resources return `10004` rather
than revealing their existence.

## Audit

### `GET /api/v1/audit` and `GET /api/v1/audit/events`

Teacher-only. Optional `event_type` and `limit` (1 to 500, default 100). Results
are scoped to the teacher's tasks, roster students, and privacy requests for those
students.

Audit details pass through recursive redaction at write time and again at read
time for defense against legacy records. Responses include IDs, result, request
ID, timestamp, and safe detail only. Biometric plaintext, raw images, base64,
embeddings, cookies, credentials, and tokens are never returned.

## Common business codes

| Code | Meaning |
|---:|---|
| `0` | Success |
| `10001` | Invalid parameters |
| `10002` | Authentication required or expired |
| `10003` | Permission or CSRF failure |
| `10004` | Not found or outside the current owner's scope |
| `20001`-`20006` | Task/check-in state and duplicate conditions |
| `30004`-`30006` | Template, match, or consent conditions |
| `40001`-`40009` | Upload, login, or face-service conditions |
| `50001` | Service dependency unavailable |
| `50002` | Internal server error |
