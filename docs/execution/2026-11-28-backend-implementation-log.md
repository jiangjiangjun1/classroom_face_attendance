# Classroom Face Attendance Backend Implementation Log

Date: 2026-11-28  
Branch: `codex/backend-implementation`

## Durable Rules

- Implementation work is delegated to subagents.
- Every subagent uses `DeepSeek-Flash` with reasoning effort `high`.
- `DeepSeek-v4-pro` is not permitted for subagents.
- Production behavior follows strict TDD with recorded RED and GREEN evidence.
- Face embeddings are exactly 128-dimensional and L2-normalized.
- Face templates are encrypted with AES-256-GCM.
- Raw images, biometric templates, databases, secrets, keys, virtual environments,
  and real student data must not be committed.
- User-owned `outputs/` and `tools/` files are untracked and must be preserved.

## Implementation Repository

Required repository:

```text
/Users/jiangjiang/Documents/GitHub/classroom_face_attendance
```

The completed Task 1 history was fetched from the legacy checkout:

```text
/Users/jiangjiang/Documents/Codex/2026-11-09/zhe/classroom-face-attendance
```

No user-owned `outputs/` or `tools/` files were modified or staged.

## Progress

### 2026-11-28: Repository migration and baseline

- Fetched the existing `codex/backend-implementation` history into the required
  GitHub checkout.
- Created the local `codex/backend-implementation` branch at prior task history.
- Preserved untracked `outputs/` and `tools/`.
- Created a fresh Python 3.12.10 virtual environment.
- Installed runtime and test dependencies without committing the environment.
- Baseline command:

```text
.venv/bin/python -m pytest -q
```

- Baseline result:

```text
.....................                                                    [100%]
21 passed in 6.34s
```

- Recorded commit: `89b4585 docs: add CI to backend execution plan`.

### 2026-11-28: CI requirement

Task 4 must add a Python 3.12 GitHub Actions workflow that:

- installs the package and test dependency group;
- compiles the application;
- runs the complete pytest suite on pushes and pull requests.

The editable installation currently fails when an untracked `outputs/` directory
exists because setuptools auto-discovery treats it as a second top-level package.
Task 4 must configure explicit application package discovery in `pyproject.toml`
before enabling CI.

### 2026-11-28: Task 2

Status: implementation delegated and in progress.

Earlier interrupted implementation attempts produced no committed or uncommitted
Task 2 source changes. The active implementation must append its RED/GREEN
evidence, changed files, tests, commit, and concerns to:

```text
.superpowers/sdd/2026-11-28-backend-implementation/task-2-report.md
```

### 2026-11-28: Task 2 implementation and verification

Status: complete with documented operational concerns.

- Implemented deterministic/configurable WeChat exchange, one-time HMAC-hashed
  enrollment tokens, atomic one-to-one student binding, student session
  authentication, versioned consent, revocable template lifecycle, 128D
  normalized face extraction, lazy configured MobileNetV2 loading, and
  AES-256-GCM template encryption with student/model-version AAD.
- Added the plan-ruling teacher endpoint `POST /api/v1/enrollment-tokens` and
  restricted issuance to students in the authenticated teacher's active classes.
- Strict TDD RED/GREEN evidence is recorded in the Task 2 report. Additional
  focused failures covered token-service transaction persistence, multi-class
  token issuance, a missing `FaceEngine` interface, and token-gated re-enrollment
  after consent revocation.
- Focused verification:

```text
.venv/bin/python -m pytest -q tests/test_student_identity.py tests/test_face_enrollment.py tests/test_crypto.py
```

Result:

```text
25 passed
```

- Full verification:

```text
.venv/bin/python -m pytest -q
```

Result:

```text
46 passed
```

- Compilation and `git diff --check` passed.
- Tests use the mock face engine and make no model-accuracy claim. Real model
  weights, optional runtime dependencies, and concurrency hardening remain
  deployment concerns recorded in the Task 2 report.
- User-owned `outputs/` and `tools/` remained untracked and untouched.

### 2026-11-28: Toolchain re-check

- Codex CLI `0.171.0-alpha.13.2` is executable and completed the Task 2
  implementation through the non-interactive `codex exec` workflow.
- The Codex CLI run reported `model: deepseek-flash`, provider `deepseek`,
  reasoning effort `high`, approval `never`, and sandbox `danger-full-access`.
- Global Codex configuration uses `model = "deepseek-flash"` and
  `model_reasoning_effort = "high"`. The Claude subagent environment also uses
  DeepSeek Flash and effort `high`; no `deepseek-v4-pro` setting remains.
- The collaboration subagent API answers calls but was not reliable for a
  controlled probe: it ignored a no-subagent instruction, created an unrelated
  Task 3 descendant, and produced no probe result. All probe descendants were
  interrupted. Future Task 3/4 work should use the verified Codex CLI workflow
  with explicit Flash/high arguments.
- Git is available at `/usr/local/bin/git`; the GitHub `origin` remote is
  configured. GitHub CLI (`gh`) is not installed.
- Python `3.12.10` and pytest `9.2.0` are available in `.venv`. The tool-check
  run completed with `46 passed in 9.78s`.
- CodeGraph CLI `0.9.4` and its MCP tools are installed. The repository was
  initialized with `codegraph init -i`; the resulting index contains 29 Python
  files, 344 nodes, and 752 edges. `codegraph_status` now reports a healthy WAL
  index with full FTS5 support.

### 2026-11-28: Branch topology

- Created local `main` at pre-implementation commit `3fbbfce`.
- Created `codex/backend-integration` from `main`.
- Merged `codex/backend-implementation` into `codex/backend-integration` with
  `--no-ff`; integration commit: `d3e43b8`.
- Merged `codex/backend-integration` into `main` with `--no-ff`; main merge
  commit: `f00b55d`.
- Verified the integrated `main` worktree with:

```text
.venv/bin/python -m pytest -q
```

Result:

```text
46 passed in 12.49s
```

- User-owned `outputs/`, `tools/`, `.codegraph/`, and `.cursor/` files remained
  untracked.

### 2026-11-28: Remote push and pull request

- Pushed pre-implementation commit `3fbbfce` as remote `main`.
- Pushed `codex/backend-integration` and `codex/backend-implementation`.
- Opened pull request #1 from `codex/backend-integration` to `main`:
  https://github.com/jiangjiangjun1/classroom_face_attendance/pull/1
- The pull request remains open and waiting for maintainer review and merge.
- Local `main` still contains the earlier local integration merge commits; they
  were not pushed. Remote `main` remains at `3fbbfce` so the pull request has a
  real implementation diff.

## Final Acceptance Checklist

- [ ] Task 2 implementation and scoped review complete.
- [ ] Task 3 implementation and scoped review complete.
- [x] Task 4 implementation and scoped review complete.
- [x] CI workflow passes the same commands used locally.
- [x] Full pytest suite passes in the required repository.
- [x] Git index contains no virtual environment, database, image, template,
  key, secret, or real student data.
- [ ] Final integration review has no open Critical or Important findings.

### 2026-11-28: Task 3 implementation and verification

Status: complete with documented operational concerns.

- Implemented teacher-owned task creation/listing, non-enumerable public task IDs,
  QR payloads, authenticated student task lookup, server-time task states, ordered
  check-in, idempotent duplicate handling, failed-attempt retention, full-roster
  dynamic results, append-only manual correction, and XLSX export.
- Added SQLite WAL mode and a 30-second busy timeout to the shared connection hook.
- TDD RED evidence included missing `app.services.attendance`, missing
  `CheckInResult`/`adjust_attendance`, missing `app.exporter`, an undefined
  `ManualAdjustment` import, incorrect duplicate request-ID mapping, a static
  public personal status, and SQLite defaulting to `delete` journal mode.
- Concurrency coverage submits twenty check-ins concurrently with both distinct
  and identical idempotency keys; each case produces exactly one success record.
- Tests use the existing mock face engine and make no model-accuracy claim.
- Task 3 implementation commit: `4aac1fd48ef5dd901cdf6caf9bbdab41398c4def`.
- Focused verification:

```text
.venv/bin/python -m pytest -q tests/test_tasks.py tests/test_checkin.py tests/test_results.py tests/test_export.py
```

Result:

```text
30 passed in 8.86s
```

- Full verification:

```text
.venv/bin/python -m pytest -q
```

Result:

```text
76 passed in 19.04s
```

- `compileall` and `git diff --check` passed.
- User-owned `outputs/`, `tools/`, `.codegraph/`, and `.cursor/` remained
  untracked and were not staged or committed.

### 2026-11-28: Task 3 review fix round

Status: complete.

- Added strict-TDD coverage for consent and roster changes during blocked
  inference, twenty identical-key success and failure races with a counting
  engine, exact failure replay, timezone normalization/export, image format,
  size, dimension and decompression-bomb limits, manual present, UTC result
  timestamps, and non-ciphertext/non-N+1 result queries.
- Focused RED result was `13 failed, 1 passed in 4.07s`.
- Focused fix GREEN result was `16 passed in 4.74s`.
- Focused Task 3 suite result was `45 passed in 12.68s`.
- Full suite result was `91 passed in 22.26s`.
- The success path now revalidates all attendance preconditions under SQLite
  `BEGIN IMMEDIATE` immediately before the authoritative write.
- Identical idempotency keys use a constrained pending/complete record, one
  inference, and one terminal attempt/result for both success and failure.
- API timestamps are explicit UTC; XLSX user-facing times use
  `Asia/Shanghai`.
- Pillow `12.3.0` was installed into `.venv` and added as a runtime dependency.
- Existing databases with `AUTO_CREATE_DB` disabled need the new
  `attendance_idempotency` table and unique key migration before deployment.
- Tests use the mock engine; no real model accuracy was evaluated or claimed.
- User-owned `outputs/`, `tools/`, `.codegraph/`, and `.cursor/` remained
  untracked and were not modified, staged, or committed.

### 2026-11-28: Final integration review fix

Status: complete with Docker registry environmental blocker.

- Enrollment and failed-attempt REDs were `2 failed` and `1 failed`; the former
  reproduced consent revocation producing an active template and token reuse,
  while the latter persisted a mismatch attempt after revocation.
- Atomic `BEGIN IMMEDIATE` revalidation now protects enrollment and failed
  attempt persistence. Enrollment tokens use `used_at IS NULL` and unexpired
  conditional compare-and-set.
- Membership deletion now records `inactive_at`; historical task rosters remain
  visible and future task rosters exclude the deleted student.
- Health checks all current tables/columns and returns `503` for empty or partial
  schemas. Fresh schema/teacher bootstrap commands, model-load warmup, process
  engine caching, and container health status parsing were added.
- Sensitive operation audits, 64-character request-ID consistency, safe Gunicorn
  logging, enrollment `413` mapping, named SQLite volume, image runtime assets,
  and deployment-smoke CI are covered.
- Final full suite: `125 passed in 40.36s`.
- Three critical race tests passed three consecutive focused runs.
- Fresh bootstrap/Gunicorn smoke: `health=healthy login=ok`.
- Compose config, Gunicorn config, CI YAML, compilation, `pip check`, and
  incremental migration checks passed.
- Docker build stopped before base-image pull due Docker Hub token resolution
  timeout; the CI job remains for registry-capable execution.
- Full fix report:
  `.superpowers/sdd/2026-11-28-backend-implementation/final-integration-fix-report.md`.

### 2026-11-28: Task 4 privacy, audit, operations, and full verification

Status: complete with documented operational concerns.

- Implemented recursive audit redaction, transaction-safe `write_audit`,
  teacher-scoped audit APIs, validated request IDs, safe request logging, and
  health checks that distinguish database and model configuration state.
- Implemented consent withdrawal and idempotent deletion requests. Deletion
  removes encrypted templates, WeChat bindings, enrollment tokens, and active
  consent while anonymizing the student. Attendance and idempotency history stay
  linked to the anonymized student so foreign keys and result totals survive.
- Added student/privacy-scoped retrieval after deletion and teacher class-boundary
  checks for privacy requests and audit records.
- Replaced remaining consent and enrollment-token timestamp output with explicit
  UTC `Z` timestamps.
- Added concrete Task 3 idempotency and Task 4 privacy schema SQL, a Round 1
  idempotency upgrade script, and migration instructions.
- Added README, API/deployment docs, Linux Gunicorn Dockerfile, Compose
  configuration, WSGI entrypoint, `.dockerignore`, all production settings, and
  Python 3.12 GitHub Actions CI. Explicit setuptools discovery keeps untracked
  workspace directories from breaking editable installation.
- Initial Task 4 RED was two collection errors for the absent `app.audit`.
  Focused GREEN reached `14 passed`.
- The first full run exposed a stale idempotency precheck race (`19` successes,
  one generic `20005`). A deterministic regression test failed at
  `assert 20005 == 0`; the terminal idempotency result is now re-read at the
  later duplicate checkpoint. The 20-request identical-key case passed ten
  consecutive runs.
- Final full suite:

```text
.venv/bin/python -m pytest -q
```

Result:

```text
111 passed in 32.47s
```

- Seeded mock-engine smoke:

```text
{'seeded_students': 1, 'rows': 1, 'status': 'present', 'xlsx_bytes': 5639}
```

- Editable installation, `compileall`, `pip check`, `git diff --check`,
  migration execution, Compose validation, and Gunicorn `--check-config` passed.
- Docker image build was attempted but Docker Hub metadata access failed with an
  authentication EOF before the base image could be pulled. The CI workflow was
  validated locally but has not run remotely because no push was requested.
- CI trace: `docs/execution/backend-ci-verification.md`.
- Full Task 4 report:
  `.superpowers/sdd/2026-11-28-backend-implementation/task-4-report.md`.
- Task 4 implementation commit: `9b9b63e`.
- User-owned `outputs/`, `tools/`, `.codegraph/`, and `.cursor/` remained
  untracked and were not modified, staged, or committed.

### 2026-11-28: Task 3 second review fix round

Status: complete.

- Reviewed-HEAD RED: `5 failed in 2.90s`.
- Expired-claim RED: `1 failed in 0.84s`.
- Focused GREEN: `8 passed in 3.07s`.
- Focused Task 2: `30 passed in 7.70s`.
- Focused Task 3: `48 passed in 16.89s`.
- Full suite: `99 passed in 28.76s`.
- Post-inference precondition results now retain the original idempotency key;
  direct and HTTP replay are exactly equal with no second inference or write.
- Pending idempotency claims use a 60-second lease token. One retry atomically
  takes over an expired claim; owner-token guards prevent the superseded owner
  from completing the same claim.
- Enrollment now invokes shared image validation before engine creation.
  Task 2 tests use real PNG/JPEG fixtures and cover GIF, 5 MiB+, and
  4096-pixel-overflow rejection before inference.
- Task 4 migration note: fresh SQLite deployments must create
  `attendance_idempotency` with the unique
  `(task_id, student_id, idempotency_key)` constraint and the `lease_token` and
  `lease_expires_at` columns. Upgrading the Fix Round 1 table requires both
  lease columns via `ALTER TABLE`. Exact DDL is carried in the Task 3 report.
- `compileall` and `git diff --check` passed.
- Tests use the mock engine; no real model accuracy was evaluated or claimed.
- User-owned `outputs/`, `tools/`, `.codegraph/`, and `.cursor/` remained
  untracked and were not modified, staged, or committed.

### 2026-11-28: Final acceptance, pull request and remote CI

Status: accepted for maintainer review.

- Implementation history was committed on `codex/backend-task-4`; final
  integration fix commit: `43fdfd5`.
- Main-agent full verification reproduced `125 passed in 38.93s`.
- The three critical race tests passed three consecutive focused runs.
- Compilation, `pip check`, `git diff --check`, `docker compose config`, and
  Gunicorn configuration validation passed with a temporary review environment.
- A fresh temporary SQLite database was bootstrapped and served by Gunicorn;
  the deployment smoke reported `health=healthy login=ok`.
- Tracked-file scanning found no virtual environment, database/WAL sidecar,
  real image, biometric template, model weights, key, private key, or real
  credential. `.env.example` remains the only allowed environment template.
- Branch `codex/backend-task-4` was pushed to `origin`.
- Pull request #2 targets `main`:
  https://github.com/jiangjiangjun1/classroom_face_attendance/pull/2
- GitHub Actions run `46148570873` completed with both jobs successful:
  - `test`: success
  - `deployment-smoke`: success
- At final verification, PR #2 was open, mergeable, and `clean`.
- The implementation remains based on the mock face engine for automated tests.
  No FAR, TAR, EER, real-model accuracy, or latency acceptance claim is made.

### 2026-11-28: Remote CI export regression fix

Status: complete.

- GitHub Actions run `46148708346` exposed an intermittent test assumption:
  `secrets.token_urlsafe(24)` generated a task `public_id` beginning with `-`,
  and the XLSX exporter correctly prefixed it to prevent spreadsheet formula
  interpretation.
- A deterministic regression now forces a generated public ID beginning with
  `-`, verifies the exact identifier is exported as a non-formula string, and
  confirms formula-looking user text is still protected.
- The repair is limited to the generated `attendance_task.public_id` path;
  user-controlled roster and adjustment values retain `_safe_text` protection.
- Focused regression command and result (repeated 10 times):

  ```text
  .venv/bin/python -m pytest -q \
    tests/test_export.py::test_xlsx_export_contains_full_roster_and_protects_formula_cells \
    tests/test_export.py::test_export_preserves_generated_public_id_starting_with_dash
  ```

  ```text
  2 passed (10 consecutive runs)
  ```

- Main-agent full verification after the repair:

  ```text
  .venv/bin/python -m pytest -q
  126 passed in 40.03s
  ```

- `compileall`, `pip check`, and `git diff --check` passed.
- Fix commit: `bad51ea`.
- Model policy: implementation was performed by a DeepSeek-Flash subagent with
  reasoning effort `high`; no DeepSeek-v4-pro agent and no Codex CLI invocation
  were used.

