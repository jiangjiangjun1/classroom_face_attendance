# Final Integration Fix Report

Branch: `codex/teacher-web-prd`

Base commit: `f309416ac70d244be59f6b176fb9071024f7a97b`

Implementation commit: `57f80c3` (`fix: close teacher web integration review findings`)

Status: all requested Critical, Important, and low-risk Minor findings were
implemented and locally verified. No push was performed. This report is not a
final re-review approval.

## Scope completed

- C1: T04 detail reads use a request sequence plus `AbortController`. Lifecycle
  actions bind their student and class identity to the accepted rendered detail.
- I1: the import link follows client-side class selection. The import page
  preselects only a valid teacher-owned class.
- I2: manual correction and results share the task-time membership predicate.
- I3: a new idempotency key returns the unique existing successful record after
  task-state validation and before mutable roster, consent, template, or face
  checks. Same-key terminal replay remains authoritative.
- I4: dashboard recent-task times use the server-side `Asia/Shanghai` display
  adapter. Rolling labels say `近 7 天`.
- I5: `/admin/tasks` is a complete teacher-owned task index with task detail and
  new-task links.
- I6: teacher activation rejects a fourth active template for the current model
  version transactionally. Re-enrollment retains superseded rows and leaves one
  current active template.
- Lifecycle JSON rejects `null`, non-object bodies, and non-string/null reasons.
- The T03 raw-token response is `Cache-Control: no-store`.
- T04 timeline times, T03 token expiry, and task evidence times use the
  `Asia/Shanghai` adapter.
- Task detail displays similarity, latest error code, and latest request ID using
  `textContent`.
- CI checks every teacher page template and JavaScript module.
- `migrations/2026-11-29_task_closed_at.sql` is documented in
  `migrations/README.md`.

## RED/GREEN evidence

### C1 and I1: T04 detail race and import context

RED command:

```bash
.venv/bin/python -m pytest -q tests/test_web_roster_pages.py \
  -k 'out_of_order_detail or import_link_tracks or import_page_contains'
```

Observed RED:

```text
FFF
3 failed, 15 deselected
```

The out-of-order module test reproduced the exact failure:

```text
displayed subtitle: 学生甲 · A-7
expected subtitle:  学生乙 · B-8
action target:      /api/v1/classes/1/students/8/unbind
```

The import tests also reproduced the stale class query and missing selected option.

GREEN command:

```bash
.venv/bin/python -m pytest -q tests/test_web_roster_pages.py \
  -k 'out_of_order_detail or import_link_tracks or import_page_contains'
```

Observed GREEN:

```text
3 passed, 15 deselected
```

The module test uses the real `app/static/admin/classes.js` and resolves student B
before student A. It asserts that the displayed subtitle and unbind request both
remain on student B.

### I2 and I3: correction roster and duplicate success

RED commands:

```bash
.venv/bin/python -m pytest -q tests/test_results.py \
  -k 'inactive_after_task_creation or inactive_by_task_creation'
.venv/bin/python -m pytest -q tests/test_checkin.py -k 'consent_revoked'
```

Observed RED:

```text
tests/test_results.py: 1 failed, 2 passed, 10 deselected
  historical member adjustment returned HTTP 404

tests/test_checkin.py: 1 failed, 29 deselected
  duplicate after consent revocation returned code 30006
  expected code 20005 with duplicate=true
```

Green commands:

```bash
.venv/bin/python -m pytest -q tests/test_results.py \
  -k 'inactive_after_task_creation or inactive_by_task_creation'
.venv/bin/python -m pytest -q tests/test_checkin.py -k 'consent_revoked'
```

Observed GREEN:

```text
3 passed, 10 deselected
1 passed, 29 deselected
```

The existing stale-precheck terminal replay regression was also rerun after the
ordering change:

```bash
.venv/bin/python -m pytest -q tests/test_checkin.py \
  -k 'stale_precheck or consent_revoked or new_key_after_success'
```

Observed GREEN:

```text
3 passed, 27 deselected
```

### I6: active-template cap

RED command:

```bash
.venv/bin/python -m pytest -q tests/test_student_admin.py \
  -k 'fourth_current_model_template'
```

Observed RED:

```text
1 failed
teacher activation returned HTTP 200 for a fourth current-model template
```

The enrollment regression was added at the same time:

```bash
.venv/bin/python -m pytest -q tests/test_face_enrollment.py \
  -k 'latest_three_templates'
```

Observed baseline coverage result:

```text
1 passed
```

This path already replaced all prior active templates transactionally. The new
test records that invariant: three prior active rows become `replaced`, one new
current-model template is active, and no history row is deleted.

Green command:

```bash
.venv/bin/python -m pytest -q tests/test_student_admin.py \
  -k 'fourth_current_model_template'
```

Observed GREEN:

```text
1 passed, 62 deselected
```

### Lifecycle malformed JSON and token cache control

RED command:

```bash
.venv/bin/python -m pytest -q tests/test_task_lifecycle.py -k 'malformed_json'
```

Observed RED:

```text
6 failed, 4 passed, 14 deselected
```

Non-object JSON produced HTTP 500; null and numeric reasons were accepted.

RED command:

```bash
.venv/bin/python -m pytest -q tests/test_student_identity.py -k 'not_cacheable'
```

Observed RED:

```text
1 failed
the raw-token response had no Cache-Control header
```

Green commands:

```bash
.venv/bin/python -m pytest -q tests/test_task_lifecycle.py -k 'malformed_json'
.venv/bin/python -m pytest -q tests/test_student_identity.py -k 'not_cacheable'
```

Observed GREEN:

```text
10 passed, 14 deselected
1 passed, 9 deselected
```

### Shanghai display, dashboard label, task index, and recognition evidence

RED command:

```bash
.venv/bin/python -m pytest -q tests/test_web_roster_pages.py -k 'shanghai'
```

Observed RED:

```text
2 failed
timeline displayed 2026-11-29T01:00:00Z
token expiry displayed 2026-11-29T01:00:00Z
```

Green command:

```bash
.venv/bin/python -m pytest -q tests/test_web_roster_pages.py -k 'shanghai'
```

Observed GREEN:

```text
2 passed
```

Dashboard RED/GREEN:

```bash
.venv/bin/python -m pytest -q tests/test_web_roster_pages.py \
  -k 'dashboard_renders_metrics or dashboard_formats_recent_task_time'
```

Observed RED:

```text
2 failed
```

Observed GREEN:

```text
2 passed
```

The known UTC fixture `2026-11-29 01:00` renders as `11-29 09:00`.

Task-index RED/GREEN:

```bash
.venv/bin/python -m pytest -q tests/test_web_task_pages.py \
  -k 'complete_teacher_owned_task_index'
```

Observed RED:

```text
1 failed
/admin/tasks returned HTTP 302 instead of a complete task list
```

Observed GREEN:

```text
1 passed, 13 deselected
```

Recognition-evidence RED/GREEN:

```bash
.venv/bin/python -m pytest -q tests/test_web_task_pages.py \
  -k 'recognition_evidence or detail_and_correction'
```

Observed RED:

```text
2 failed
the result table lacked similarity and recognition-evidence columns
```

Observed GREEN:

```text
2 passed, 14 deselected
```

The actual production task module renders:

```text
42.0%
错误码 30005 · 请求 ID recognition-request-01
```

A null-evidence RED/GREEN cycle then caught `Number(null) -> 0.0%`:

```bash
.venv/bin/python -m pytest -q tests/test_web_task_pages.py \
  -k 'recognition_evidence or placeholder_for_missing_recognition'
```

Observed final GREEN:

```text
2 passed, 14 deselected
```

Missing time, similarity, error code, and request ID now render as `--`.

## Full verification

Final full-suite command:

```bash
.venv/bin/python -m pytest -q
```

Observed final result:

```text
311 passed in 79.85s (0:01:19)
```

Additional required checks:

```bash
.venv/bin/python -m compileall -q app scripts
.venv/bin/python -m pip check
node --experimental-default-type=module --check app/static/admin/app.js
node --experimental-default-type=module --check app/static/admin/classes.js
node --experimental-default-type=module --check app/static/admin/tasks.js
git diff --check
```

Observed:

```text
compileall: exit 0, no output
pip check: No broken requirements found.
JavaScript syntax: exit 0, no output for all three modules
git diff --check: exit 0, no output
```

Teacher asset check:

```bash
test -f app/static/admin/app.css
for asset in app/templates/admin/*.html app/static/admin/*.js; do
  test -f "$asset" || exit 1
done
```

Observed: exit 0 with no output.

Sensitive tracked-file scan:

```bash
git ls-files | rg -i \
  '\.(db|db-wal|db-shm|sqlite|sqlite3|sqlite-wal|sqlite-shm|pem|key|pt|pth|jpg|jpeg|png|webp)$'
```

Observed: exit 1 with no output, meaning no tracked path matched an excluded
database, key, model-weight, or raster-image artifact.

## Files

Production and CI:

- `.github/workflows/backend-ci.yml`
- `app/routes/tasks.py`
- `app/routes/tokens.py`
- `app/services/attendance.py`
- `app/services/student_admin.py`
- `app/static/admin/app.js`
- `app/static/admin/classes.js`
- `app/static/admin/tasks.js`
- `app/templates/admin/classes.html`
- `app/templates/admin/dashboard.html`
- `app/templates/admin/import_roster.html`
- `app/templates/admin/task_detail.html`
- `app/templates/admin/task_index.html`
- `app/web.py`

Documentation:

- `README.md`
- `docs/API.md`
- `docs/DEPLOYMENT.md`
- `docs/execution/2026-11-29-teacher-web-log.md`
- `docs/superpowers/plans/2026-11-29-teacher-web.md`
- `migrations/README.md`

Tests:

- `tests/test_checkin.py`
- `tests/test_face_enrollment.py`
- `tests/test_results.py`
- `tests/test_student_admin.py`
- `tests/test_student_identity.py`
- `tests/test_task_lifecycle.py`
- `tests/test_web_roster_pages.py`
- `tests/test_web_task_pages.py`

## Residual risks and deferred items

- A real-browser smoke was not rerun after this fix wave. The JavaScript
  regressions import and exercise the production modules with controlled DOM and
  out-of-order promise harnesses, but they do not replace a Chromium interaction
  pass.
- The final independent whole-branch re-review has not been run. This report must
  not be represented as that approval.
- `/admin/tasks` is intentionally a simple complete list with no pagination.
  This satisfies the requested teacher-safe discoverability fix; very large task
  histories may later need pagination or filtering.
- The broader approved UI exploration items that were outside this consolidated
  finding list, such as T03 roster search/binding/template filters, remain
  unchanged. They are not required to close C1, I1-I6, or the listed low-risk
  Minor fixes.
- No changes were pushed or merged.
