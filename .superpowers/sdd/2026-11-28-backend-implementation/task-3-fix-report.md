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

## Second Fix Round

Status: complete.

- Post-inference precondition failures retain the original idempotency request
  ID, making direct and HTTP replays exactly equal without a second inference.
- Pending claims use a bounded lease token. Expired claims are atomically taken
  over by one recovery owner; owner-token checks prevent the previous owner from
  completing after takeover.
- Enrollment performs the same image validation as check-in before creating the
  engine. PNG/JPEG fixtures are real encoded files, and GIF, 5 MiB+, and
  4096-pixel-overflow inputs are rejected with zero inference calls.
- Exact Task 4 create-table and lease-upgrade DDL is documented in the Task 3
  report and execution log because this repository has no migration framework.

Verification:

```text
Reviewed-HEAD RED: 5 failed in 2.90s
Expired-claim RED: 1 failed in 0.84s
Focused GREEN: 8 passed in 3.07s
Focused Task 2: 30 passed in 7.70s
Focused Task 3: 48 passed in 16.89s
Full suite: 99 passed in 28.76s
compileall: passed
git diff --check: passed
```

This supersedes the Fix Round 1 concern about permanently pending claims. Tests
still use the mock face engine and make no real model-accuracy claim.
