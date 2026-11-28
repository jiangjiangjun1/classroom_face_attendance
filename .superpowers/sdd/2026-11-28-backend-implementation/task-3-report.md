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
