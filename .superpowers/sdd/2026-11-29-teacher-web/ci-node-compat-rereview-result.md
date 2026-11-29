# CI Node Compatibility Rereview

Scope: commit `534b0fe` against base `b7a5531`

## Spec Compliance

- Pass: `classes.js`, `tasks.js`, and `app.js` are copied unchanged from
  `app/static/admin/` into a temporary directory. A generated `package.json`
  declares `{"type":"module"}`, and the harness is written as `harness.mjs`.
- Pass: the Node subprocess command is exactly `["node", "harness.mjs"]`.
  There are no Node compatibility flags, including the unsupported
  `--experimental-default-type=module`.
- Pass: the roster and task behavior tests dynamically import the staged
  production modules and retain their DOM, fetch, event, error, and rendering
  assertions. The patch replaces only the subprocess/module-loading plumbing;
  it does not replace behavior tests with source-string checks.
- Pass: no production behavior changed. The commit changes only the execution
  log, the two Web behavior-test files, and the new test harness.
- Pass: the focused and full-suite verification claims are credible and were
  independently reproduced.

## Findings

### Critical

None.

### Important

None.

### Minor

None.

## Evidence

- `git rev-parse` confirms `534b0fe^` is exactly
  `b7a553118a0ede4d85164a18627f99024e245baa`.
- `git diff --name-status b7a5531..534b0fe` lists only:
  `docs/execution/2026-11-29-teacher-web-log.md`,
  `tests/test_web_roster_pages.py`,
  `tests/test_web_task_pages.py`, and
  `tests/web_module_harness.py`.
- `git diff --exit-code b7a5531..534b0fe -- app wsgi.py migrations scripts
  pyproject.toml requirements.txt` returned no diff.
- `tests/web_module_harness.py` copies `module_name` and `app.js`, writes the
  temporary package manifest as `{"type":"module"}`, writes `harness.mjs`, and
  executes `node_harness_command(harness_name)` from the temporary directory.
- `node_harness_command()` returns only `["node", "harness.mjs"]`, and
  `test_web_node_harness_command_has_no_version_sensitive_flags` locks that
  contract.
- The production modules import `./app.js`; staging both files in the same
  module package satisfies that dependency without referencing the checkout
  through a `file:` URL.
- The diff leaves the JavaScript scenario bodies and behavioral assertions
  unchanged. It only changes `await import(...)` targets and delegates
  subprocess execution to the shared harness.
- Focused verification:
  `.venv/bin/python -m pytest -q -p no:cacheprovider
  tests/test_web_roster_pages.py tests/test_web_task_pages.py`
  produced `38 passed in 7.53s`.
- Full verification:
  `.venv/bin/python -m pytest -q -p no:cacheprovider`
  produced `312 passed in 77.53s`.
- `git diff --check b7a5531..534b0fe` produced no output.
- A repository search found no remaining
  `--experimental-default-type=module` occurrence outside the excluded
  untracked directories.
- GitHub API metadata for CI run `46213696310` confirms the workflow ran on
  base SHA `b7a5531` and that job `141192848271` failed in its full-test step.
  The documented `11 failed, 300 passed` result accounts for 311 prior tests;
  the current suite's 312 count is consistent with adding the regression test.

## Final Verdict

Approved.
