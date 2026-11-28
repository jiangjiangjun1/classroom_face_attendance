# Backend CI Verification Trace

Date: 2026-11-28

Workflow: `.github/workflows/backend-ci.yml`

## Configured contract

- Triggers: every push and every pull request.
- Runner: `ubuntu-latest`.
- Python: `3.12` through `actions/setup-python@v5`.
- Install: `python -m pip install -e ".[test]"`.
- Compile: `python -m compileall -q app`.
- Tests: `python -m pytest -q`.
- Repository permissions: read-only contents.
- Timeout: 20 minutes.

## Local equivalent

The following commands reproduce the workflow steps in the required repository:

```text
.venv/bin/python -m pip install -e ".[test]"
.venv/bin/python -m compileall -q app
.venv/bin/python -m pytest -q
```

Observed results:

```text
Successfully built classroom-face-attendance
Successfully installed classroom-face-attendance-0.1.0
compileall exit code 0
111 passed in 32.47s
```

The editable install succeeded while the protected untracked `outputs/` and
`tools/` directories were present, proving explicit setuptools package
discovery prevents unrelated top-level directories from breaking installation.

## Additional checks

- `.github/workflows/backend-ci.yml` and `compose.yaml` parse as YAML.
- The workflow contains the required Python 3.12 setup, compileall, and pytest
  commands.
- `docker compose -f compose.yaml config --no-interpolate` succeeds.
- Gunicorn `23.0.0` accepts `wsgi:app` with `--check-config`.
- The Task 4 SQL migration creates `attendance_idempotency` and
  `privacy_request` in a scratch SQLite database.

## Remote execution

No remote GitHub Actions run was triggered because this Task 4 change was not
pushed. The workflow is ready for the next push or pull request. The local
equivalent of every required CI command completed successfully.
