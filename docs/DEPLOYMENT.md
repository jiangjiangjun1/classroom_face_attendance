# Production Deployment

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
- includes application code, documentation, migrations, deployment scripts, and
  model runtime dependencies;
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

## CI

`.github/workflows/backend-ci.yml` runs for every push and pull request on Ubuntu
with Python 3.12. It installs `.[test]`, runs `python -m compileall -q app`, and
runs the complete pytest suite. A separate deployment-smoke job builds the
production image with `INSTALL_MODEL_DEPS=false`, bootstraps a fresh schema and
teacher, starts Gunicorn, and asserts health plus teacher login.

Before release, also run:

```bash
git diff --check
git ls-files | rg -i '\.(db|sqlite|sqlite3|pem|key|pt|pth|jpg|jpeg|png|webp)$'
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
