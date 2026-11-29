# Classroom Face Attendance

Flask + SQLite teacher Web application and backend for a single-school classroom
face-attendance prototype. The current milestone implements the teacher P0 flow:
login and forced password change, class/roster management, student binding and
T04 template lifecycle actions, task creation and lifecycle, full-roster results,
manual corrections, XLSX export, server-generated QR codes, audit views, and
student-side APIs for binding, consent, enrollment, check-in, and privacy
deletion.

The system verifies a submitted image against one enrolled student template. It
does not provide liveness detection, location proof, or a claim that the person
in the image is physically in the classroom.

## Teacher Web

The teacher application is rendered from Flask templates under `/admin` and calls
the same `/api/v1` services used by the student mini-program. It has no Node build
chain and serves local CSS and JavaScript modules without an external CDN.

| Page | Route | Behavior |
|---|---|---|
| Login | `/admin/login` | Teacher login, lockout feedback, forced-password-change redirect. |
| Change password | `/admin/change-password` | Mandatory initial-password rotation; 12-character minimum. |
| Task overview | `/admin` | Rolling seven-day metrics and recent teacher-owned tasks. |
| Classes and roster | `/admin/classes` | Class selection, add/edit students, binding/template state, one-time enrollment tokens, and T04 student detail drawer. |
| Roster import | `/admin/classes/import` | Two-column XLSX import with class selection and transactional validation. |
| New task | `/admin/tasks/new` | Teacher-owned class selection, server-time task publication, and QR preview. |
| Task detail | `/admin/tasks/<task_id>` | Complete roster results, recognition evidence, status filters, corrections, end/cancel actions, and XLSX export. |
| Task QR | `/admin/tasks/<task_id>/qrcode` | Server-generated SVG QR containing the public task ID and check-in path. |
| Audit | `/admin/audit` | Teacher-scoped audit filters and visible privacy requests. |
| Task index | `/admin/tasks` | Complete teacher-owned task list with detail and new-task links. |

Task detail and XLSX export use the task-time roster snapshot rule. Results
include current active memberships plus memberships that became inactive after
the task was created, and exclude memberships already inactive at task creation.
The workbook has one header row and one data row per included student; result
summary counts appear on the page and JSON response, not as workbook tally rows.

T04 is implemented. The `/admin/classes` student detail drawer shows redacted
binding, consent, template, model-version, class, and audit-timeline metadata and
supports reason-required unbind, activate, deactivate, and re-enrollment actions.
Teachers never receive raw images, encrypted blobs, nonces, tags, or feature
vectors. Detail reads are sequenced so a stale response cannot replace a newer
student, and destructive actions use the student identity currently rendered in
the drawer. Teacher-facing timeline and token-expiry times render in
`Asia/Shanghai`.

At most three active templates are allowed for the current model version. Teacher
activation rejects a fourth template with HTTP `409` without deleting or
deactivating existing history. Re-enrollment replaces the prior active template
set in one transaction and preserves superseded rows as non-active history.

T11 privacy settings are a future requirement. The current milestone shows
privacy deletion requests in `/admin/audit`, but it does not implement
configurable retention periods, configurable deletion deadlines, privacy-setting
persistence, or T11 enforcement controls. Do not describe those settings as
implemented.

Static teacher assets are:

- `app/templates/admin/base.html` and the page templates;
- `app/static/admin/app.css`;
- `app/static/admin/app.js`;
- `app/static/admin/dashboard.js`, `classes.js`, `tasks.js`, and `audit.js`.

Authenticated pages are sent with `Cache-Control: no-store`. Mutation requests use
the teacher Session and `X-CSRF-Token`. The server remains authoritative for
ownership, roster membership, time, uniqueness, and audit.

See [docs/API.md](docs/API.md) for every API route and request body, and
[docs/DEPLOYMENT.md](docs/DEPLOYMENT.md) for schema setup, migration, and security
operations.

## Local setup

Python 3.12 is required.

```bash
python3.12 -m venv .venv
.venv/bin/python -m pip install -e ".[test]"
cp .env.example .env
```

For local development, set `AUTO_CREATE_DB=true`, use a local SQLite path, and
explicitly opt into mock WeChat and face services. Generate local-only key values
instead of reusing placeholders:

```bash
python -c 'import secrets; print(secrets.token_urlsafe(48))'
python -c 'import base64, secrets; print(base64.b64encode(secrets.token_bytes(32)).decode())'
```

```dotenv
APP_ENV=development
SECRET_KEY=<random-local-session-secret>
DATABASE_URL=sqlite:///instance/attendance.db
AUTO_CREATE_DB=true
TEACHER_USERNAME=teacher
TEACHER_PASSWORD=<random-local-password>
TEACHER_MUST_CHANGE_PASSWORD=false
WECHAT_MODE=mock
WECHAT_ALLOW_MOCK=true
ENROLLMENT_TOKEN_HASH_KEY=<independent-random-local-key>
ENROLLMENT_TOKEN_TTL_SECONDS=600
CONSENT_NOTICE_VERSION=2026-11-28-v1
FACE_ENGINE=mock
FACE_ALLOW_MOCK=true
FACE_MODEL_VERSION=mock-v1
TEMPLATE_AES_KEY=<base64-encoded-32-byte-local-key>
SESSION_COOKIE_SECURE=false
```

Start the development server:

```bash
.venv/bin/flask --app wsgi:app run --debug
```

Open `http://127.0.0.1:5000/admin/login`. The mock engine is deterministic and
exists for tests and local demonstrations. It makes no face-recognition accuracy
claim. Production uses `FACE_ENGINE=mobilenet`, a mounted weight artifact, and
`FACE_ALLOW_MOCK=false`.

For a fresh database without startup schema creation, use the supported bootstrap:

```bash
.venv/bin/python -m scripts.bootstrap
```

An existing database from before Task 1 requires the versioned `closed_at`
migration described in [docs/DEPLOYMENT.md](docs/DEPLOYMENT.md).

Run verification:

```bash
.venv/bin/python -m pytest -q
.venv/bin/python -m compileall -q app scripts
.venv/bin/python -m pip check
git diff --check
```

## Server-time and QR behavior

Task creation requires offset-aware `start_at` and `end_at` values. The API
normalizes them to UTC. The displayed state is derived from server time in this
order: cancelled, explicitly closed, scheduled, open, then time-closed. A task is
open only while `start_at <= server_now < end_at`; closing or cancelling cannot be
reversed through these endpoints, and neither accepts check-ins.

The QR route does not encode a URL built from user-supplied text. It generates an
SVG QR from a JSON payload containing the random `public_id` and
`/checkin/<public_id>` path. Students still undergo session, roster, server-time,
consent, template, idempotency, and image checks after scanning.

## Production

```bash
cp .env.example .env
# Fill every placeholder in .env. Generate independent random keys.
docker compose build
docker compose run --rm backend python -m scripts.bootstrap
docker compose up -d
```

The container runs Gunicorn on Linux and listens on port `8000`. Application
code, templates, static assets, documentation, migrations, and deployment scripts
are baked into the image. Secrets come from the environment, SQLite data is
stored in the named `attendance-data` volume, and model weights are mounted
read-only from `./models/weights`. None of those assets are copied into the image.

## Privacy behavior

- Withdrawing consent immediately stops face matching and revokes active templates.
- A deletion request removes encrypted face templates, WeChat identity bindings,
  enrollment tokens, and current consent. The student is anonymized instead of
  physically deleting attendance rows, preserving required historical facts and
  `attendance_idempotency` foreign keys.
- Audit details are recursively redacted before storage and again before API
  output. Images, base64 payloads, embeddings, passwords, cookies, authorization
  values, tokens, secrets, and encrypted template fields are excluded.
- Request logs contain method, path, status, duration, and request ID only. Query
  strings, bodies, cookies, authorization headers, and exception content are not
  logged.
- XLSX exports write user-controlled cells as plain text to prevent formula
  injection.
- One-time enrollment tokens are returned only when issued and stored as keyed
  hashes; audit output excludes raw tokens.

T11 privacy settings remain future work as described above. The student
mini-program, liveness detection, production model evaluation, and tested
database backup/restore are also outside this teacher-Web milestone.

Never commit `.env`, databases, backups, real student data, photos, encrypted
templates, keys, model weights, virtual environments, `.codegraph`, `.cursor`,
`outputs`, or `tools`. The repository's `.gitignore` excludes local artifacts.
