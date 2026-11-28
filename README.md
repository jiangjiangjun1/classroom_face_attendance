# Classroom Face Attendance Backend

Flask + SQLite backend for a single-school classroom face-attendance prototype.
It implements teacher authentication, roster import, one-time student binding,
versioned consent, AES-256-GCM face-template storage, server-time attendance
tasks, idempotent check-in, full-roster results, manual correction, XLSX export,
privacy deletion, audit redaction, and operational health checks.

The system verifies a submitted image against one enrolled student template. It
does not provide liveness detection, location proof, or a claim that the person
in the image is physically in the classroom.

## Local setup

Python 3.12 is required.

```bash
python3.12 -m venv .venv
.venv/bin/python -m pip install -e ".[test]"
cp .env.example .env
```

For local development, set `AUTO_CREATE_DB=true`, use a local SQLite path, and
explicitly opt into mock WeChat and face services:

```dotenv
APP_ENV=development
SECRET_KEY=local-development-only
DATABASE_URL=sqlite:///instance/attendance.db
AUTO_CREATE_DB=true
TEACHER_USERNAME=teacher
TEACHER_PASSWORD=local-password-123
TEACHER_MUST_CHANGE_PASSWORD=false
WECHAT_MODE=mock
WECHAT_ALLOW_MOCK=true
FACE_ENGINE=mock
FACE_ALLOW_MOCK=true
FACE_MODEL_VERSION=mock-v1
```

The mock engine is deterministic and exists for tests and local demonstrations.
It makes no face-recognition accuracy claim. Production uses `FACE_ENGINE=mobilenet`
with a mounted weight artifact and `FACE_ALLOW_MOCK=false`.

Start the development server:

```bash
.venv/bin/flask --app wsgi:app run --debug
```

Run verification:

```bash
.venv/bin/python -m compileall -q app
.venv/bin/python -m pytest -q
```

## Production

```bash
cp .env.example .env
# Fill every placeholder in .env. Generate independent random keys.
docker compose build
docker compose run --rm backend python -m scripts.bootstrap
docker compose up -d
```

The container runs Gunicorn on Linux and listens on port `8000`. Application
code, documentation, migrations, and deployment scripts are baked into the
image. Secrets come from the environment, SQLite data is stored in the named
`attendance-data` volume, and model weights are mounted read-only from
`./models/weights`. None of those assets are copied into the image.

See [docs/API.md](docs/API.md) and [docs/DEPLOYMENT.md](docs/DEPLOYMENT.md).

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

Never commit `.env`, databases, backups, real student data, photos, encrypted
templates, keys, model weights, or virtual environments. The repository's
`.gitignore` excludes these local artifacts.
