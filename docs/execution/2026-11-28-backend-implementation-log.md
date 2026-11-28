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

## Final Acceptance Checklist

- [ ] Task 2 implementation and scoped review complete.
- [ ] Task 3 implementation and scoped review complete.
- [ ] Task 4 implementation and scoped review complete.
- [ ] CI workflow passes the same commands used locally.
- [ ] Full pytest suite passes in the required repository.
- [ ] Git index contains no virtual environment, database, image, template,
  key, secret, or real student data.
- [ ] Final integration review has no open Critical or Important findings.

