# Task 4 Report

## Status

DONE_WITH_CONCERNS

Branch: `codex/backend-task-4`

Base: `39a3bd9`

Implementation commit: `9b9b63e`

No subagents were spawned. Protected untracked paths `outputs/`, `tools/`,
`.codegraph/`, and `.cursor/` were preserved and were not staged or committed.

## Implemented

- Recursive audit redaction in `app/audit.py` for raw images, base64/data URLs,
  embeddings and numeric feature vectors, encrypted template fields, passwords,
  secrets, authorization values, cookies, keys, and tokens.
- `write_audit(...)` stores only minimal event evidence and works inside an
  existing transaction. It supplies an internal request ID when called outside
  an HTTP request.
- Teacher-scoped `GET /api/v1/audit` and `/api/v1/audit/events` routes. Scope is
  limited to the teacher's own tasks, roster students, and their privacy
  requests. Stored detail is redacted again when read.
- Request-ID middleware that accepts only `[A-Za-z0-9._-]{1,128}` and replaces
  invalid values. Request logs contain method, path, status, duration, and
  request ID only. Query strings, bodies, cookies, authorization values, and
  exception text are excluded.
- Health reporting that distinguishes:
  - healthy database/model configuration;
  - degraded model configuration;
  - unavailable database with HTTP 503 and code `50001`.
  Model paths and all secrets are omitted.
- `PrivacyRequest` persistence and student/teacher-scoped privacy APIs:
  - `POST /api/v1/privacy/requests`;
  - `GET /api/v1/privacy/requests`;
  - `GET /api/v1/privacy/requests/<id>`.
- Consent withdrawal immediately revokes consent and disables every reusable
  template with audit evidence.
- Deletion immediately removes encrypted templates, WeChat identity bindings,
  enrollment tokens, and active consent state. It anonymizes the student number
  and name while preserving attendance facts.
- Historical attendance, attempt, adjustment, and `attendance_idempotency`
  records remain linked to the anonymized student, so their foreign keys and
  attendance totals remain valid.
- Repeat deletion calls return the same terminal request ID and status.
  Previously deleted students can read status from their privacy-scoped session.
- Teacher access to privacy details is limited to students in that teacher's
  classes. Cross-teacher access returns `404`.
- Explicit UTC API timestamps now include current student consent,
  enrollment-token expiry, privacy requests, audit records, and health checks.
- Concrete SQL artifacts:
  - `migrations/2026-11-28_task4_schema.sql`;
  - `migrations/2026-11-28_task3_idempotency_round1_upgrade.sql`;
  - `migrations/README.md`.
- Production artifacts:
  - `README.md`;
  - `docs/API.md`;
  - `docs/DEPLOYMENT.md`;
  - `Dockerfile`;
  - `compose.yaml`;
  - `.dockerignore`;
  - `wsgi.py`.
- Linux Docker runtime uses Gunicorn, runs as a non-root user with a read-only
  root filesystem, receives secrets through the environment, mounts the database
  directory, and mounts model weights read-only. No secrets, weights, data, or
  virtual environment are copied into the image.
- GitHub Actions workflow `.github/workflows/backend-ci.yml` runs on every push
  and pull request with Python 3.12, installs `.[test]`, runs
  `python -m compileall -q app`, and runs the full pytest suite.
- Explicit setuptools package discovery allows editable installs while the
  untracked `outputs/` and `tools/` directories remain present.
- Full integration coverage exercises:
  teacher login, class creation, XLSX roster import, enrollment-token issuance,
  student binding, consent, face enrollment, task creation, mock check-in,
  teacher full-roster results, manual correction, XLSX export, and audit access.

## Strict TDD Evidence

### Initial Task 4 RED

Command:

```text
.venv/bin/python -m pytest -q \
  tests/test_audit.py tests/test_privacy.py tests/test_api_timestamps.py \
  tests/test_integration.py tests/test_app.py
```

Observed:

```text
ModuleNotFoundError: No module named 'app.audit'
Interrupted: 2 errors during collection
2 errors in 0.54s
```

This was the expected failure: audit and privacy behavior did not exist.

### Intermediate RED/GREEN checks

The first implementation run had `3 failed, 11 passed`. Two failures were test
harness corrections: the direct service call needed an application context, and
the shared test app needed an explicit mock model configuration. The production
failure was request logging using a less useful format; it was changed to
`GET /path status=...`.

The next run had one production failure: audits created by a direct service call
outside an HTTP request had no request ID. `write_audit` now creates a bounded
`internal-<uuid>` correlation value in that case.

Task 4 focused GREEN:

```text
14 passed in 4.17s
```

### Full-suite concurrency defect

The first complete post-implementation suite run exposed:

```text
FAILED tests/test_checkin.py::test_twenty_concurrent_checkin_requests_keep_one_success_record[True]
assert 19 == 20
109 passed, 1 failed in 31.76s
```

Root cause: a request can read no idempotency row before the winner commits, then
reach the later existing-attendance-record check after commit. That stale path
returned generic duplicate `20005` instead of the key's terminal successful
result.

A deterministic regression test forced the stale initial lookup:

```text
.venv/bin/python -m pytest -q \
  tests/test_checkin.py::test_same_key_after_stale_precheck_returns_terminal_success
```

Observed RED:

```text
AssertionError: assert 20005 == 0
1 failed in 1.14s
```

Fix: re-read the idempotency row at the later duplicate-record checkpoint and
return its complete terminal result before considering a generic duplicate.

Regression GREEN:

```text
2 passed in 1.51s
```

The 20-request identical-key concurrency case passed ten consecutive runs:

```text
10 x 1 passed
```

## Final Verification

Task 4 focused suite:

```text
.venv/bin/python -m pytest -q \
  tests/test_audit.py tests/test_privacy.py tests/test_api_timestamps.py \
  tests/test_integration.py tests/test_app.py
```

Result:

```text
14 passed in 3.98s
```

Full suite:

```text
.venv/bin/python -m pytest -q
```

Result:

```text
111 passed in 32.47s
```

Seeded mock-engine smoke test used an in-memory database with one teacher,
class, roster member, consent, encrypted active template, open task, and present
record. It queried results and generated XLSX:

```text
{'seeded_students': 1, 'rows': 1, 'status': 'present', 'xlsx_bytes': 5639}
```

Compilation, dependency, and whitespace checks:

```text
.venv/bin/python -m compileall -q app
.venv/bin/python -m pip check
git diff --check
```

Result:

```text
No broken requirements found.
```

Editable installation with protected untracked directories present:

```text
.venv/bin/python -m pip install -e ".[test]"
```

Result:

```text
Successfully installed classroom-face-attendance-0.1.0
```

Migration validation in a scratch SQLite database created:

```text
attendance_idempotency
privacy_request
ix_attendance_idempotency_student_id
ix_attendance_idempotency_task_id
unique (task_id, student_id, idempotency_key)
```

Production entrypoint validation:

```text
.venv/bin/gunicorn --check-config --bind 127.0.0.1:0 wsgi:app
```

Exit code: `0`.

Compose/YAML validation:

- `docker compose -f compose.yaml config --no-interpolate` succeeds.
- workflow and Compose files parse as YAML;
- CI contains the required Python 3.12, compileall, and full pytest commands.

## Security and data-artifact review

- Tests assert that audit write and audit read paths remove biometrics, raw
  images, base64, passwords, cookies, authorization values, tokens, and
  encrypted template fields.
- Tests assert teacher audit and privacy boundaries across separate teachers.
- Logs exclude query strings and auth headers.
- No real image, embedding, encrypted template, database, key, secret, model
  weight, or virtual environment was staged.
- `.gitignore` now excludes common database sidecars, key formats, model weight
  formats, and raster image formats.
- `.dockerignore` excludes the protected untracked directories, secrets,
  databases, instance data, model weights, tests, and tooling.

## Concerns

- The Dockerfile was parsed and Compose configuration validated, but the image
  build could not complete on this machine because Docker Hub image metadata
  requests failed with an authentication token EOF. The base image is
  `python:3.12-slim`; no repository code caused the failure.
- GitHub Actions has not executed remotely because the branch was not pushed.
  Every required workflow command passed locally; the trace is recorded in
  `docs/execution/backend-ci-verification.md`.
- Tests use the deterministic mock face engine. No real model accuracy,
  performance, or weight-loading claim is made.
- SQLite remains a single-writer deployment. The production topology uses one
  Gunicorn worker with multiple threads and documents the scaling boundary.

## Final integration review fix

Status: complete with the Docker registry environmental blocker documented in
`final-integration-fix-report.md`.

Strict TDD RED/GREEN evidence:

- Enrollment lifecycle and token CAS RED: `2 failed in 1.75s`; consent
  revocation during inference returned HTTP `200`, and two synchronized token
  consumers both returned success. GREEN after atomic precondition revalidation
  and conditional token consumption: `17 passed in 6.04s`.
- Failed-recognition revocation RED: `1 failed in 0.85s`; observed `30005` with
  persisted similarity instead of `30006`. GREEN: `4 passed in 1.93s`.
- Deleted-student roster lifecycle RED: `1 failed in 1.00s`; membership remained
  active. GREEN with `inactive_at` and task-time filtering: `10 passed in 3.85s`.
- Empty/partial schema health RED: both returned HTTP `200`. Bootstrap RED:
  module absent. GREEN: `3 passed in 3.04s`; final deployment tests:
  `5 passed in 4.72s`.
- Engine cache/health readiness RED: duplicate engines, zero readiness probes,
  and absent container health helper. GREEN: `3 passed in 0.63s`.
- Audit/request-ID/enrollment-413 RED: wrong `10001` code, unchanged 80-character
  request ID, and missing audit events. GREEN: `6 passed in 2.53s`.

Final verification:

```text
.venv/bin/python -m pytest -q
125 passed in 40.36s
```

The three Critical/race regressions passed three consecutive focused runs.
Fresh bootstrap plus Gunicorn health/login passed locally. Compose, Gunicorn
config, incremental migrations, compilation, `pip check`, and `git diff --check`
passed. Docker image build was blocked before the base-image pull by Docker Hub
token resolution timeout; the CI deployment-smoke job remains in place.
