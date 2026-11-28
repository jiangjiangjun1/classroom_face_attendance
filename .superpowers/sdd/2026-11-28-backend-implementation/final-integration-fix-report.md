# Final Integration Fix Report

## Status

DONE_WITH_ENVIRONMENTAL_CONCERNS

Branch: `codex/backend-task-4`

Base: `a06b18c`

No subagents were spawned. The protected untracked paths `outputs/`, `tools/`,
`.codegraph/`, and `.cursor/` were not staged or committed.

## Fixed findings

### Critical

1. Enrollment now performs inference outside a write transaction, then enters
   `BEGIN IMMEDIATE` on SQLite and reloads the active student, bound WeChat
   identity, current unrevoked consent, enrollment token validity, and template
   state before consuming a re-enrollment token or inserting/replacing a
   template. Consent revocation returns `40006`; deletion/session invalidation
   returns `10002`. Token consumption is a conditional update requiring
   `used_at IS NULL`, the expected student, and an unexpired token.
2. Failed recognition persistence now runs the full final precondition check
   inside its `BEGIN IMMEDIATE` transaction. Revocation or deletion during
   inference completes the idempotency request without storing an attempt or
   similarity.
3. Added the complete idempotent fresh-schema/teacher bootstrap command,
   independent teacher bootstrap, schema/column health checks, and HTTP `503`
   for empty or partially migrated databases. Login is covered after bootstrap.

### Important

1. Removed Gunicorn access logging; Flask's validated application request logger
   remains the only access log. A live request containing a query secret emitted
   only method/path/status/duration/request ID.
2. Added redacted, transaction-local audit events for consent grant, face
   template activation, token issuance, results access, and export.
3. Added `ClassStudent.inactive_at`, transactional membership deactivation on
   privacy deletion, migration backfill for already-removed students, and
   task-creation-time roster filtering. Historical tasks remain visible; future
   tasks exclude deleted students.
4. Health probes and caches the configured face model load, keeps HTTP model
   degradation separate from database/schema unavailability, and the container
   health helper fails any non-healthy status by default. Manual-only deployments
   can explicitly set `HEALTH_ALLOW_DEGRADED=true`.
5. Added a process/config engine cache plus a per-engine lock. Concurrent lazy
   loading is covered by a one-load test.
6. Standardized request IDs at 1-64 characters across ingress and audit storage;
   invalid or oversized values are replaced, not truncated.
7. Compose now uses a named writable SQLite volume initialized from the image's
   unprivileged-user-owned directory. The image includes docs, migrations, and
   runtime scripts.
8. Added a Docker deployment-smoke CI job with model dependencies disabled,
   fresh bootstrap, Gunicorn startup, health/login checks, container health
   command verification, and a query-string log assertion. The existing Python
   3.12 install/compile/full-pytest job remains.

### Easy minors

- Enrollment HTTP `413` now maps to `40001`.
- `.gitignore` excludes `.env.*`, SQLite `.db-wal`/`.db-shm`, and preserves
  `.env.example`.
- README/image documentation now matches the files copied into the image.
- Enrollment token reuse has conditional compare-and-set coverage.

## Strict TDD evidence

### Enrollment lifecycle and token CAS

RED:

```text
2 failed in 1.75s
```

- Consent revoked during `extract()` still returned HTTP `200`.
- Two synchronized token consumers both returned `True`.

GREEN:

```text
17 passed in 6.04s
```

Additional deletion-during-inference regression after the shared transaction
fix:

```text
2 passed in 1.53s
```

### Failed check-in after revocation

RED:

```text
1 failed in 0.85s
```

- Observed `30005` with a persisted mismatch similarity instead of `30006`.

GREEN:

```text
4 passed in 1.93s
```

### Historical/future roster lifecycle

RED:

```text
1 failed in 1.00s
```

- Deleted student's `ClassStudent.is_active` remained `True`.

GREEN:

```text
10 passed in 3.85s
```

### Health and bootstrap

RED:

- Empty database returned HTTP `200`.
- A schema missing `class_student.inactive_at` returned HTTP `200`.
- `python -m scripts.bootstrap` did not exist.

GREEN:

```text
3 passed in 3.04s
```

Final deployment/bootstrap tests:

```text
5 passed in 4.72s
```

### Model cache and container readiness

RED:

- Repeated factory calls returned distinct engines.
- Health did not call the readiness warmup.
- Container health helper did not exist.

GREEN:

```text
3 passed in 0.63s
```

### Audit, request ID, and enrollment 413

RED:

- Enrollment `413` returned code `10001`.
- An 80-character request ID was accepted unchanged.
- Sensitive-operation audit events were missing.

GREEN:

```text
6 passed in 2.53s
```

## Final verification

Focused integration suite:

```text
80 passed in 29.42s
```

Critical race tests repeated three times:

```text
3 passed in 1.88s
3 passed in 1.60s
3 passed in 1.59s
```

Full suite:

```text
125 passed in 40.36s
```

Compilation, dependency, and whitespace checks:

```text
.venv/bin/python -m compileall -q app scripts
.venv/bin/python -m pip check
git diff --check
```

Result:

```text
No broken requirements found.
```

Deployment checks:

- Fresh schema/teacher bootstrap succeeded twice against the same scratch DB.
- Gunicorn started against that DB and `scripts/deployment_smoke.py` reported
  `health=healthy login=ok`.
- `scripts/healthcheck.py` reported `health status=healthy`.
- A Gunicorn request to `/api/v1/health?token=query-secret` produced only
  `GET /api/v1/health status=200 duration_ms=... request_id=...`.
- `gunicorn --check-config` passed with the production worker/thread settings.
- `docker compose --env-file .env.example config` passed and resolved the named
  `attendance-data` volume.
- `.github/workflows/backend-ci.yml` parses with both `test` and
  `deployment-smoke` jobs.
- Task 3 Round 1 lease-column SQL and the final membership lifecycle SQL both
  applied to scratch SQLite databases. The final migration backfilled an
  already-removed student's membership with `is_active=0` and the stored
  deletion timestamp.

## Environmental blocker

The local Docker image build could not fetch `python:3.12-slim`:

```text
failed to fetch anonymous token:
dial tcp [2a03:2880:f112:83:face:b00c:0:25de]:443: i/o timeout
```

The Dockerfile parsed and loaded its build definition before registry access
failed. The deployment-smoke job remains in CI for execution in an environment
with Docker registry access.

## Remaining concerns

- Docker registry access was unavailable locally, so the final image build and
  in-container smoke job are not locally proven end-to-end.
- GitHub Actions has not run remotely because no push was requested.
- The repository still has range-constrained dependencies without a universal
  lock file. Platform-specific CPU model wheels make a general lock impractical
  here; `docs/DEPLOYMENT.md` records the release-pinning concern.
- Tests use deterministic mock embeddings/engines. No real face-model accuracy
  or performance claim is made.

## Remote CI regression: export-safe task IDs

After the first remote CI success, the PR synchronize run
`46148708346` exposed a deterministic test gap through a random value:

```text
tests/test_export.py::test_xlsx_export_contains_full_roster_and_protects_formula_cells
assert "'-J2yKerATt5..." == "-J2yKerATt5..."
1 failed, 124 passed
```

`secrets.token_urlsafe(24)` can generate a `public_id` beginning with `-`.
The exporter correctly protected that text for spreadsheet safety, while the
test assumed the raw ID would always be written unchanged.

The repair keeps formula-injection protection for user-controlled text and
preserves the generated task identifier through a dedicated trusted-token
path. It is only used for the generated `attendance_task.public_id`; all roster,
course, reason, request, and other user-influenced values still pass through
`_safe_text`.

Deterministic regression coverage forces a public ID beginning with `-`,
asserts the exact ID is exported, asserts the cell is not an Excel formula, and
continues to assert formula-looking user text is prefixed.

Verification:

```text
.venv/bin/python -m pytest -q tests/test_export.py::test_xlsx_export_contains_full_roster_and_protects_formula_cells tests/test_export.py::test_export_preserves_generated_public_id_starting_with_dash
2 passed (repeated 10 times)

.venv/bin/python -m pytest -q
126 passed in 40.03s
```

The fix commit is `bad51ea`. Compilation, dependency, and whitespace checks
also passed after the repair.
