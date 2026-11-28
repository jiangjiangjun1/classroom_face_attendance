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

## Final Acceptance Checklist

- [ ] Task 2 implementation and scoped review complete.
- [ ] Task 3 implementation and scoped review complete.
- [ ] Task 4 implementation and scoped review complete.
- [ ] CI workflow passes the same commands used locally.
- [ ] Full pytest suite passes in the required repository.
- [ ] Git index contains no virtual environment, database, image, template,
  key, secret, or real student data.
- [ ] Final integration review has no open Critical or Important findings.

