# Production Deployment

This deployment supports the Flask teacher Web application under `/admin`, the
student-facing `/api/v1` endpoints, server-generated task QR SVGs, and the
existing Gunicorn/SQLite topology.

## Supported topology

The reference Linux deployment uses one Gunicorn process with four threads and a
persistent SQLite database. This matches SQLite's single-writer model. Do not
raise worker count for a SQLite deployment. The face model is loaded lazily once
per process/config and guarded by a lock; one worker avoids duplicate model
memory across workers.

If load exceeds SQLite or one process, move the database to a supported network
database and revise transaction/idempotency tests before scaling workers.

## Required environment

Copy `.env.example` outside version control and replace every placeholder:

| Setting | Production requirement |
|---|---|
| `APP_ENV` | `production` |
| `LOG_LEVEL` | Normally `INFO` |
| `SECRET_KEY` | Unique random session-signing secret |
| `DATABASE_URL` | Absolute persistent SQLite path, normally `sqlite:////app/instance/attendance.db` |
| `AUTO_CREATE_DB` | `false`; apply migrations explicitly |
| `TEACHER_USERNAME` | Initial teacher account |
| `TEACHER_PASSWORD` | Strong initial password; rotate after first login |
| `TEACHER_MUST_CHANGE_PASSWORD` | `true` |
| `WECHAT_APP_ID` / `WECHAT_APP_SECRET` | Production mini-program credentials |
| `WECHAT_MODE` | `live` |
| `WECHAT_ALLOW_MOCK` | `false` |
| `ENROLLMENT_TOKEN_HASH_KEY` | Independent random HMAC key |
| `ENROLLMENT_TOKEN_TTL_SECONDS` | Short lifetime, default `600` |
| `CONSENT_NOTICE_VERSION` | Approved privacy-notice version |
| `FACE_ENGINE` | `mobilenet` |
| `FACE_ALLOW_MOCK` | `false` |
| `FACE_MODEL_WEIGHTS` | Container path to mounted `.pt` weights |
| `FACE_MODEL_VERSION` | Frozen model version matching enrolled templates |
| `FACE_MATCH_THRESHOLD` | Threshold selected on validation data |
| `TEMPLATE_AES_KEY` | Base64 or hex encoded 32-byte key |
| `SESSION_COOKIE_SECURE` | `true` behind HTTPS |
| `IDEMPOTENCY_WAIT_SECONDS` | Maximum replay wait, default `30` |
| `IDEMPOTENCY_LEASE_SECONDS` | Stale claim takeover delay, default `60` |
| `HEALTH_ALLOW_DEGRADED` | `false` for face attendance; `true` only for explicit manual-attendance-only operation |

Generate independent values, for example:

```bash
python -c 'import secrets; print(secrets.token_urlsafe(48))'
python -c 'import base64, secrets; print(base64.b64encode(secrets.token_bytes(32)).decode())'
```

Keep the database and template key under separate access control. A database
backup without the key must not be usable to recover face templates.

## Teacher Web assets and runtime

The teacher UI is server-rendered with Jinja and uses local static modules. There
is no Node installation or frontend build stage in development, CI, or the
container.

| Asset group | Path |
|---|---|
| Page shell and pages | `app/templates/admin/` |
| Shared styles | `app/static/admin/app.css` |
| Shared API/CSRF module | `app/static/admin/app.js` |
| Page modules | `dashboard.js`, `classes.js`, `tasks.js`, `audit.js` under `app/static/admin/` |

Flask serves these through `/static/admin/...`. The production image must include
the `app/templates` and `app/static` trees; they are application assets and do not
contain secrets. Do not replace them with a CDN dependency.

Teacher page responses are `Cache-Control: no-store`. Browser mutations use the
teacher Session plus `X-CSRF-Token`. Reverse-proxy or WAF rules must preserve the
cookie and CSRF header and must not cache authenticated `/admin` HTML responses.

Implemented teacher pages:

- `/admin/login`;
- `/admin/change-password`;
- `/admin`;
- `/admin/tasks` (complete teacher-owned task index);
- `/admin/classes`;
- `/admin/classes/import`;
- `/admin/tasks/new`;
- `/admin/tasks/<task_id>`;
- `/admin/tasks/<task_id>/qrcode`;
- `/admin/audit`.

The T04 student detail drawer is available from `/admin/classes` and is
implemented. T11 configurable privacy settings are a future requirement; this
deployment does not provide retention configuration, deletion-deadline
configuration, or T11 enforcement controls. Existing privacy deletion requests
are visible on `/admin/audit`.

Task QR images are generated on the server as SVG from the random task
`public_id` and `/checkin/<public_id>` path. No external QR service or image
storage is required.

## Fresh database bootstrap

The supported fresh-database path creates the complete current SQLAlchemy
schema and idempotently creates the configured initial teacher. It does not
depend on `AUTO_CREATE_DB`.

Local checkout:

```bash
python -m scripts.bootstrap
```

Compose:

```bash
docker compose build
docker compose run --rm backend python -m scripts.bootstrap
docker compose up -d
```

Running the bootstrap command again is safe. To create or repair only the
configured teacher on an already-current database:

```bash
python -m scripts.bootstrap_teacher
```

Health checks verify every current table and column. An empty or partially
migrated database returns HTTP `503`, not a healthy response.

## Existing database migration

Back up the database before changing schema. For an existing Round 1 database:

```bash
sqlite3 instance/attendance.db < migrations/2026-11-28_task4_schema.sql
```

If `attendance_idempotency` already exists from Task 3 Fix Round 1, inspect it:

```bash
sqlite3 instance/attendance.db 'PRAGMA table_info(attendance_idempotency);'
```

Only if `lease_token` and `lease_expires_at` are missing:

```bash
sqlite3 instance/attendance.db \
  < migrations/2026-11-28_task3_idempotency_round1_upgrade.sql
```

For a database that predates membership lifecycle timestamps, apply:

```bash
sqlite3 instance/attendance.db \
  < migrations/2026-11-28_final_integration.sql
```

Databases created before the teacher-Web task lifecycle need the explicit
`closed_at` column. Check first because the migration is intentionally
non-idempotent:

```bash
sqlite3 instance/attendance.db 'PRAGMA table_info(attendance_task);'
```

Only if `closed_at` is absent:

```bash
sqlite3 instance/attendance.db \
  < migrations/2026-11-29_task_closed_at.sql
```

After all migrations, run the bootstrap teacher command if the initial teacher
must be created or repaired, start the application against the database, and
require `/api/v1/health` to report `data.status=healthy` and
`data.checks.database.schema.status=ok`. Health detects missing current tables
and columns and returns `503` when the schema is incomplete.

Set `AUTO_CREATE_DB=false` in production. Startup schema creation is only for
local development and must not substitute for release-controlled migrations.

## Docker and Gunicorn

```bash
cp .env.example .env
# populate .env with production values
docker compose build
docker compose run --rm backend python -m scripts.bootstrap
docker compose up -d
```

The image:

- uses Python 3.12 Linux and Gunicorn;
- includes application code, Jinja templates, local teacher static assets,
  documentation, migrations, deployment scripts, and model runtime
  dependencies;
- receives secrets through the environment;
- uses the named `attendance-data` volume for writable SQLite storage, populated
  from the image directory already owned by the unprivileged `app` user;
- mounts `./models/weights` read-only;
- runs as an unprivileged user with a read-only root filesystem;
- excludes `.env`, databases, weights, test artifacts, and real data from the
  build context through `.dockerignore`.

To omit large model runtime packages for a manual-attendance-only environment:

```bash
INSTALL_MODEL_DEPS=false docker compose build
```

Production face enrollment/check-in still requires the real model packages and
mounted weights.

For an explicitly manual-attendance-only deployment, set
`HEALTH_ALLOW_DEGRADED=true`. The default is `false`, so an unconfigured or
unloadable face model causes the container health check to fail.

## Model provisioning

1. Build and validate the model offline.
2. Place only the approved weight artifact under `models/weights/`.
3. Set `FACE_MODEL_WEIGHTS` to its container-relative path.
4. Keep `FACE_MODEL_VERSION` fixed for templates created against that artifact.
5. Mount the weights read-only; never copy them into the Git checkout or image.
6. Verify `/api/v1/health` reports `data.status=healthy` before enabling
   automatic attendance. The health check probes and caches the configured
   weight load without returning filesystem paths or secrets.

Do not change model version and compare new embeddings against old templates.
Re-enrollment is required when the model version changes.

## Backup, retention, and deletion

- Run daily SQLite backups while writes are quiesced or via SQLite's online backup
  mechanism.
- Verify restoration at least once per semester.
- Roll backups for no longer than 30 days and do not selectively restore a
  withdrawn student's biometric data.
- Online deletion removes encrypted template rows immediately. Historical
  attendance facts remain linked to an anonymized student to preserve required
  reporting and foreign-key integrity.
- Audit evidence is minimal: event, actor/resource IDs, result, request ID,
  timestamp, counts, and reason where required. Never add raw request bodies.

## Observability

Gunicorn access logging is disabled. Application request logs use the validated
`X-Request-ID`, method, path, response status, and duration. They exclude query
strings, request bodies, cookies, authorization headers, image data, embeddings,
exception messages, and tokens.

Monitor:

- `/api/v1/health` HTTP status and `data.status`; the bundled container health
  check requires `healthy` unless `HEALTH_ALLOW_DEGRADED=true` is explicitly set;
- database availability and backup freshness;
- disk space and SQLite WAL growth;
- face-model configuration status and inference failures;
- check-in duplicate/retry rate and request latency;
- privacy deletion status and audit pipeline health.

## Security controls

- Keep `SECRET_KEY`, `ENROLLMENT_TOKEN_HASH_KEY`, and `TEMPLATE_AES_KEY`
  independent and outside the repository.
- Use HTTPS and `SESSION_COOKIE_SECURE=true`. Cookies are HttpOnly and
  SameSite=Lax.
- Keep the database and template key under separate access control.
- Teacher mutations require the Session and CSRF token; student APIs use the
  WeChat-backed student Session.
- Enforce teacher task/class ownership and student roster scope on the server.
  Hiding buttons is not an authorization boundary.
- Do not return raw images, encrypted template fields, nonces, tags, feature
  vectors, enrollment tokens, or credentials to teacher pages.
- Use the request-ID middleware and safe request logging. Do not enable request
  body, query-string, cookie, authorization-header, image, or embedding logging
  in a reverse proxy.
- Export user-controlled workbook text as plain text to prevent spreadsheet
  formula injection.
- Do not commit `.env`, databases, database WAL/SHM files, backups, photos,
  templates, keys, model weights, virtual environments, `.codegraph`, `.cursor`,
  `outputs`, or `tools`.

## CI

`.github/workflows/backend-ci.yml` runs for every push and pull request on Ubuntu
with Python 3.12. It installs `.[test]`, compiles the application, verifies the
teacher shell/styles/script exist, and runs the complete pytest suite. The static
teacher check intentionally requires no Node installation or frontend build
chain. A separate deployment-smoke job builds the production image with
`INSTALL_MODEL_DEPS=false`, bootstraps a fresh schema and teacher, starts
Gunicorn, and asserts health plus teacher login.

Before release, also run:

```bash
.venv/bin/python -m pytest -q
.venv/bin/python -m compileall -q app scripts
.venv/bin/python -m pip check
git diff --check
git ls-files | rg -i '\.(db|db-wal|db-shm|sqlite|sqlite3|pem|key|pt|pth|jpg|jpeg|png|webp)$'
```

The final command should return no production secret, database, photo, or model
artifact. Test source code may reference image fixtures but must not commit real
student images.

## Known deployment concern

The application dependencies remain range-constrained without a committed
transitive lock file. CPU model wheels are platform-specific, so the current
repository does not include a universal lock. For a regulated release, generate
and test a platform-specific lock (or immutable image digest) and retain that
artifact alongside the release record.
