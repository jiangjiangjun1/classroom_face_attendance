# Task 3 Report

## Status

DONE_WITH_CONCERNS

Branch: `codex/backend-task-3`

Base: `1aec51d`

Task 3 implementation commit: `4aac1fd48ef5dd901cdf6caf9bbdab41398c4def`

## Implemented

- Teacher-owned task creation and listing with cryptographically random, non-enumerable
  public IDs and QR payload data.
- Authenticated student public-task lookup with server-derived state, remaining time,
  current personal status, and check-in eligibility.
- Half-open server-time state rules: `scheduled` before `start_at`, `open` from
  `start_at` inclusive to `end_at` exclusive, `closed` at `end_at`, and `cancelled`
  taking precedence.
- Ordered authenticated check-in pipeline:
  task state, active roster membership, current consent, compatible active template,
  idempotency/duplicate check, mock face inference, similarity threshold, and atomic
  success-record/attempt/audit writes.
- Idempotent replay by `Idempotency-Key`, duplicate-record handling for a new key,
  and recovery after concurrent `UNIQUE(task_id, student_id)` races.
- Twenty-request concurrent check-in coverage for both identical and distinct
  idempotency keys.
- Failed-attempt retention with status, error code, similarity, attempt time, and
  request ID; raw images are never retained.
- Dynamic full-roster results for `present`, `absent`, `unregistered`,
  `consent_missing`, `template_unavailable`, `recognition_failed`, `excused`, and
  `revoked`.
- Teacher-only result summaries that always account for the complete active roster.
- Append-only manual adjustment events for `present`, `absent`, `excused`, and
  `revoked`, with reason, teacher, old/new state, and audit event.
- Teacher-only XLSX export with Chinese labels, raw status codes, fixed timestamp
  formatting, full roster, and spreadsheet formula-injection protection.
- SQLite file connections now enable WAL mode and a 30-second busy timeout in
  production connection setup.
- Request correlation IDs remain separate from check-in idempotency keys.

## Strict TDD Evidence

Tests use the existing `MockFaceEngine`. No model-accuracy claim is made.

### Baseline

Command:

```text
.venv/bin/python -m pytest -q
```

Result:

```text
46 passed in 9.84s
```

### Task creation, state, and public lookup - RED

Command:

```text
.venv/bin/python -m pytest -q tests/test_tasks.py
```

Observed:

```text
E   ModuleNotFoundError: No module named 'app.services.attendance'
1 error in 0.20s
```

### Task creation, state, and public lookup - GREEN

Command:

```text
.venv/bin/python -m pytest -q tests/test_tasks.py
```

Result:

```text
5 passed in 1.40s
```

### Check-in pipeline - RED

Command:

```text
.venv/bin/python -m pytest -q tests/test_checkin.py
```

Observed:

```text
E   ImportError: cannot import name 'CheckInResult' from
    'app.services.attendance'
1 error in 0.28s
```

### Check-in pipeline - GREEN

Command:

```text
.venv/bin/python -m pytest -q tests/test_checkin.py
```

Result at this cycle:

```text
11 passed in 3.42s
```

### Idempotency response defect - RED

The focused test failed because a duplicate using a new key echoed `present` as
the idempotency value:

```text
assert duplicate.get_json()["data"]["request_id"] == "later-duplicate"
E   AssertionError: assert 'present' == 'later-duplicate'
1 failed in 0.64s
```

Fix:

```text
1 passed in 0.66s
```

### Request correlation versus idempotency - RED

The focused test failed because the response correlation ID was replaced by the
idempotency key:

```text
assert response.get_json()["request_id"] == "correlation-id-123"
E   AssertionError: assert 'idempotency-separate' == 'correlation-id-123'
1 failed in 0.74s
```

After separating the two identifiers:

```text
13 passed in 4.10s
```

### Results and manual correction - RED

Command:

```text
.venv/bin/python -m pytest -q tests/test_results.py
```

Observed:

```text
E   ImportError: cannot import name 'adjust_attendance' from
    'app.services.attendance'
1 error
```

The first implementation run then exposed a concrete missing import:

```text
E   NameError: name 'ManualAdjustment' is not defined
4 failed, 2 passed
```

After correction:

```text
6 passed in 2.66s
```

The passing results schema covers all eight required statuses and verifies
`sum(summary.values()) == total`.

### XLSX export - RED

Command:

```text
.venv/bin/python -m pytest -q tests/test_export.py
```

Observed:

```text
E   ModuleNotFoundError: No module named 'app.exporter'
1 error in 0.51s
```

### XLSX export - GREEN

Command:

```text
.venv/bin/python -m pytest -q tests/test_export.py
```

Result:

```text
3 passed in 1.08s
```

The test scans every workbook cell and verifies no cell has `data_type == "f"`.
Course name, student names, and adjustment reasons beginning with `=`, `+`, `-`,
or `@` are neutralized.

### Dynamic public personal status - RED

Public lookup incorrectly reported `absent` after a present record:

```text
assert data["my_status"] == "present"
E   AssertionError: assert 'absent' == 'present'
1 failed in 0.56s
```

After using the shared full-roster derivation and consent/template preconditions:

```text
.venv/bin/python -m pytest -q tests/test_tasks.py
6 passed in 1.96s
```

### SQLite WAL production behavior - RED

File-backed SQLite connections were in rollback-journal mode:

```text
assert str(journal_mode).lower() == "wal"
E   AssertionError: assert 'delete' == 'wal'
1 failed in 0.26s
```

After configuring WAL and `busy_timeout=30000` in the shared connection hook:

```text
2 passed in 0.41s
```

The concurrent uniqueness test no longer enables WAL manually.

### Twenty-request concurrency

The same file-backed concurrency test was run with twenty distinct idempotency
keys and twenty identical idempotency keys:

```text
.venv/bin/python -m pytest -q \
  tests/test_checkin.py::test_twenty_concurrent_checkin_requests_keep_one_success_record

2 passed in 0.63s
```

Each case requires exactly one successful record and nineteen duplicate
responses.

## Final Verification

Focused command from the task brief:

```text
.venv/bin/python -m pytest -q \
  tests/test_tasks.py tests/test_checkin.py tests/test_results.py tests/test_export.py
```

Result:

```text
30 passed in 8.86s
```

Full suite:

```text
.venv/bin/python -m pytest -q
```

Result:

```text
76 passed in 19.04s
```

Compilation:

```text
.venv/bin/python -m compileall -q app tests
```

Exit code: `0`.

Whitespace validation:

```text
git diff --check
```

Exit code: `0`.

## Changed Files

- `app/__init__.py`
- `app/extensions.py`
- `app/services/attendance.py`
- `app/routes/tasks.py`
- `app/routes/attendance.py`
- `app/exporter.py`
- `tests/attendance_helpers.py`
- `tests/test_tasks.py`
- `tests/test_checkin.py`
- `tests/test_results.py`
- `tests/test_export.py`

The implementation commit contains eleven files and does not change the existing
Task 1 model schema.

## Test Coverage

- Task-state boundaries and cancellation precedence.
- Authenticated public lookup, QR payload, personal status, and roster mismatch.
- Teacher-owned class validation for task creation.
- Early, expired, and cancelled check-in rejection before inference.
- Consent-before-template-before-duplicate-before-inference ordering.
- Successful mock-face match and no raw-image persistence.
- Failed-attempt retention across repeated attempts.
- Same-key idempotent replay and new-key duplicate handling.
- Separate request correlation and idempotency identifiers.
- Twenty-way distinct-key and identical-key uniqueness races.
- WAL mode and SQLite busy timeout.
- Full dynamic status roster and balanced summary.
- Append-only adjustments, latest-state precedence, teacher ownership, and original
  record timestamp preservation.
- Teacher-only XLSX download and formula-injection protection.

## Self-Review

- Task state is always derived from server time; no mutable task status column is
  trusted for check-in decisions.
- Teacher endpoints keep numeric task IDs private to teacher-owned views, while
  student task lookup and check-in use unguessable public IDs.
- Check-in performs roster, consent, template, model-version, and duplicate checks
  before inference. Missing prerequisites return before the engine is called.
- The slow inference step occurs after ending the read transaction. Success writes
  the attendance record, attempt, and audit event in one commit.
- A uniqueness race rolls back, reloads the winning record, and returns a duplicate
  result instead of exposing an integrity error.
- Attendance rows retain every active roster member and apply the latest append-only
  adjustment over the derived state.
- Manual adjustments never update or delete the original attendance record or
  original check-in timestamp.
- Export user-controlled strings are sanitized before workbook insertion and are
  verified not to produce formula cells.
- Attendance rows, attempts, and audit details contain no image bytes, base64 image
  payloads, or plaintext embeddings.
- `git ls-tree` found no committed image, model-weight, database, key, or secret
  artifact.

## Concerns

- The real MobileNetV2 adapter and accuracy were not exercised; this task used the
  mandated deterministic mock engine and makes no model-accuracy claim.
- The twenty-request test is a single-process SQLite concurrency test. It validates
  uniqueness and idempotency behavior, but it is not a production load or P95
  performance benchmark.
- Idempotency keys use the existing `AttendanceAttempt.request_id` field because the
  Task 1 schema has no separate idempotency column. The implementation keeps
  correlation IDs separate in API responses and audit logs, but a future schema
  migration could add a dedicated constrained idempotency field.

## Protected Paths

`outputs/`, `tools/`, `.codegraph/`, and `.cursor/` were not edited, removed,
staged, or committed. They remain untracked user-owned paths. No virtual
environment, database, key, secret, raw photo, real student data, or model weight
was committed.

## Fix Round 1

Status: complete. The Critical and Important review findings are addressed, and
both Minor findings are covered.

### Critical and Important Fixes

- Added constrained `AttendanceIdempotency` records keyed by
  `(task_id, student_id, idempotency_key)`. A request closes its read transaction,
  claims the key, performs inference outside a database transaction, and stores
  the exact terminal result. Concurrent identical-key requests wait for that
  result instead of invoking inference again.
- Success writes now begin an SQLite `BEGIN IMMEDIATE` transaction after
  inference, then re-read the task cancellation/time state, active roster
  membership, current unrevoked consent, and the originally used active
  compatible templates/model version. The attendance record, attempt, audit
  event, and terminal idempotency result commit in that transaction.
- Failed inference and mismatch attempts and their terminal idempotency results
  commit atomically. Replaying a failure returns the original message, status,
  similarity, and timestamp without another inference or write.
- Task creation requires timezone-aware input and normalizes it to UTC. API
  timestamps use explicit `Z`; workbook timestamps convert stored UTC to
  `Asia/Shanghai`.
- Check-in validates a maximum 5 MiB image, JPEG/PNG encoded content, decoded
  width and height no greater than 4096, and Pillow decompression-bomb warnings
  before creating a face engine or invoking inference. Unsafe images return
  `40001`.
- Roster result queries join students once and project only template
  `student_id`, `status`, and `model_version`, excluding encrypted ciphertext
  and lazy per-student loads. Public task lookup uses a single-student status
  path.
- Corrected the manual-revocation test name and added a true manual-present test.

### Strict TDD Evidence

The first test collection attempt found Pillow absent from `.venv`. Pillow
`12.3.0` was installed into the existing environment and added to project
runtime dependencies.

Focused RED command:

```text
.venv/bin/python -m pytest -q \
  tests/test_checkin.py::test_precondition_change_during_inference_prevents_attendance_record \
  tests/test_checkin.py::test_twenty_concurrent_checkin_requests_keep_one_success_record \
  tests/test_checkin.py::test_identical_failure_keys_infer_once_and_persist_one_terminal_attempt \
  tests/test_checkin.py::test_failed_attempt_replay_returns_original_terminal_response \
  tests/test_checkin.py::test_checkin_rejects_unsafe_images_before_inference \
  tests/test_tasks.py::test_task_creation_requires_timezone_aware_input \
  tests/test_export.py::test_export_renders_known_utc_timestamp_as_asia_shanghai \
  tests/test_results.py::test_attendance_rows_project_template_metadata_without_ciphertext_or_n_plus_one \
  tests/test_results.py::test_result_timestamps_have_explicit_utc_offsets
```

Observed RED:

```text
13 failed, 1 passed in 4.07s
```

The failures showed both blocking-engine races committing `present`, 20
identical failure keys causing two inference calls at that point, generic
failure replay, unsafe images reaching inference, naive task times accepted,
UTC exported without Shanghai conversion, ciphertext loaded, and bare
timestamps returned.

Focused GREEN command:

```text
.venv/bin/python -m pytest -q \
  tests/test_checkin.py::test_precondition_change_during_inference_prevents_attendance_record \
  tests/test_checkin.py::test_twenty_concurrent_checkin_requests_keep_one_success_record \
  tests/test_checkin.py::test_identical_failure_keys_infer_once_and_persist_one_terminal_attempt \
  tests/test_checkin.py::test_failed_attempt_replay_returns_original_terminal_response \
  tests/test_checkin.py::test_checkin_rejects_unsafe_images_before_inference \
  tests/test_checkin.py::test_checkin_accepts_real_jpeg \
  tests/test_tasks.py::test_task_creation_requires_timezone_aware_input \
  tests/test_export.py::test_export_renders_known_utc_timestamp_as_asia_shanghai \
  tests/test_results.py::test_attendance_rows_project_template_metadata_without_ciphertext_or_n_plus_one \
  tests/test_results.py::test_result_timestamps_have_explicit_utc_offsets \
  tests/test_results.py::test_manual_present_overrides_absent_without_creating_face_record
```

Result:

```text
16 passed in 4.74s
```

Focused Task 3 suite:

```text
.venv/bin/python -m pytest -q \
  tests/test_tasks.py tests/test_checkin.py tests/test_results.py tests/test_export.py
```

Result:

```text
45 passed in 12.68s
```

Full suite:

```text
.venv/bin/python -m pytest -q
```

Result:

```text
91 passed in 22.26s
```

`compileall` and `git diff --check` also pass.

### Migration Requirement

This fix adds the `attendance_idempotency` table and its unique constraint on
`(task_id, student_id, idempotency_key)`. Fresh databases created by
`db.create_all()` receive it automatically, and the concurrency tests use fresh
file-backed databases. Deployments that disable `AUTO_CREATE_DB` or manage
production schemas externally must apply an equivalent create-table migration
before enabling this version. No existing attendance table column was changed.

Tests continue to use the deterministic mock face engine. No model-accuracy claim
is made.

## Fix Round 2

Status: complete. This round closes the remaining scoped re-review findings and
supersedes the Fix Round 1 pending-claim concern.

### Fixes

- Every post-inference precondition result now carries the original
  `Idempotency-Key`. A blocking consent-revocation test proves the first
  `CheckInResult`, a direct replay, the stored terminal result, and the HTTP
  response `code`/`message`/`data` are identical without another inference or
  write.
- Pending idempotency claims now carry a bounded 60-second lease token and lease
  expiry. An expired claim is atomically taken over by exactly one retry with a
  new token; other retries wait. Owner-token checks run inside the final
  `BEGIN IMMEDIATE` write transaction so a superseded owner cannot complete or
  overwrite the claim.
- Enrollment now invokes the shared 5 MiB/JPEG-PNG/4096-pixel/decompression-bomb
  validator before engine creation or inference. Task 2 enrollment tests use
  real encoded PNG/JPEG fixtures, and GIF, oversize, and oversized-dimension
  cases prove the counting engine is not called.
- Exact Task 4 migration DDL is documented below because the repository has no
  migration framework or migrations directory.

### Strict TDD Evidence

Reviewed-HEAD RED for exact replay and enrollment rejection:

```text
5 failed in 2.90s
```

The failures were: a missing original request ID on a post-inference
precondition result and enrollment accepting GIF, oversized bytes, oversized
width, and oversized height. A valid-JPEG enrollment control passed separately.

Expired-claim RED before takeover support:

```text
1 failed in 0.84s
```

Focused GREEN:

```text
8 passed in 3.07s
```

Focused Task 2 suite:

```text
30 passed in 7.70s
```

Focused Task 3 suite:

```text
48 passed in 16.89s
```

Full suite:

```text
99 passed in 28.76s
```

`compileall` and `git diff --check` passed.

### Task 4 SQLite Migration Note

For a fresh database, the exact create-table DDL is:

```sql
CREATE TABLE attendance_idempotency (
    id INTEGER NOT NULL PRIMARY KEY,
    task_id INTEGER NOT NULL REFERENCES attendance_task(id),
    student_id INTEGER NOT NULL REFERENCES student(id),
    idempotency_key VARCHAR(64) NOT NULL,
    state VARCHAR(16) NOT NULL,
    attempt_id INTEGER REFERENCES attendance_attempt(id),
    response_code INTEGER,
    response_message TEXT,
    response_status VARCHAR(40),
    response_http_status INTEGER,
    response_duplicate BOOLEAN,
    checked_at DATETIME,
    similarity FLOAT,
    model_version VARCHAR(80),
    source VARCHAR(32),
    lease_token VARCHAR(64),
    lease_expires_at DATETIME,
    created_at DATETIME NOT NULL,
    completed_at DATETIME,
    CONSTRAINT uq_attendance_idempotency_scope
        UNIQUE (task_id, student_id, idempotency_key)
);
CREATE INDEX ix_attendance_idempotency_task_id
    ON attendance_idempotency (task_id);
CREATE INDEX ix_attendance_idempotency_student_id
    ON attendance_idempotency (student_id);
```

If the Fix Round 1 table already exists without leases, Task 4 must add:

```sql
ALTER TABLE attendance_idempotency ADD COLUMN lease_token VARCHAR(64);
ALTER TABLE attendance_idempotency
    ADD COLUMN lease_expires_at DATETIME;
```

Tests continue to use the deterministic mock face engine. No model-accuracy claim
is made.
