# Task 3 Fix Report

## Status

DONE_WITH_CONCERNS

Branch: `codex/backend-task-3`

Fix commit: the commit containing this report.

## Review Findings Closed

- Critical: post-inference, pre-write validation now runs inside SQLite
  `BEGIN IMMEDIATE` for task cancellation/time, active roster membership,
  current notice-version consent, and the originally used active compatible
  templates/model version. Blocking-engine tests revoke consent and deactivate
  roster membership during inference; neither produces an attendance record.
- Important: a constrained `attendance_idempotency` record atomically claims
  `(task_id, student_id, idempotency_key)` before inference and stores the exact
  terminal response. Twenty identical-key requests produce one inference and one
  terminal attempt for both matching and mismatching images.
- Important: task input requires an explicit timezone; all API timestamps use
  explicit UTC `Z`; XLSX human-facing times convert stored UTC to
  `Asia/Shanghai`.
- Important: check-in rejects images over 5 MiB, non-JPEG/PNG content, decoded
  dimensions over 4096, and Pillow decompression bombs with `40001` before
  inference.
- Minor: the mislabeled manual test is now a revocation test, with a separate
  true manual-present test.
- Minor: result roster reads join students once, project template metadata
  without ciphertext, and public task lookup uses a focused single-student
  status path.

## Verification

Focused RED:

```text
13 failed, 1 passed in 4.07s
```

Focused GREEN:

```text
16 passed in 4.74s
```

Focused Task 3 suite:

```text
45 passed in 12.68s
```

Full suite:

```text
91 passed in 22.26s
```

`compileall` and `git diff --check` passed.

## Migration Requirement

The fix adds the `attendance_idempotency` table with a unique constraint on
`(task_id, student_id, idempotency_key)`. Fresh `db.create_all()` databases get
the table automatically. Deployments with `AUTO_CREATE_DB` disabled must apply
the equivalent create-table migration before rollout. No existing table column
was changed.

## Concerns

- Real MobileNetV2 accuracy was not evaluated. Tests use the mandated
  deterministic mock engine and make no model-accuracy claim.
- The concurrency tests are single-process SQLite integration tests, not a
  production load or latency benchmark.
- A crashed process can leave a pending idempotency claim that other identical
  requests wait on until the configured timeout. The response then reports
  processing rather than taking over the claim.

## Protected Paths

`outputs/`, `tools/`, `.codegraph/`, and `.cursor/` were not modified, staged, or
committed.
