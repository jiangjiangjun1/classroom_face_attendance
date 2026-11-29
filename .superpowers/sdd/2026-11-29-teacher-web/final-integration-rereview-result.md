# Final Integration Scoped Re-review

Review range: `f309416..d40e57c`

Code commit: `57f80c3`

Ledger/report-only commit: `d40e57c`

Mode: independent, read-only review. No production code, tests, docs, migrations,
or Git state were changed. This result file is the only artifact written.

## Verdict Summary

All original Critical and Important findings are `ADDRESSED`. No new Critical or
Important regression was found. Two Minor implementation gaps and one Minor
verification gap remain; none blocks this scoped integration merge.

## Original Findings

| Severity | Original finding | Verdict |
|---|---|---|
| Critical | T04 stale response/action target | **ADDRESSED** |
| Important | Import context follows selected class | **ADDRESSED** |
| Important | Historical task-roster correction | **ADDRESSED** |
| Important | Duplicate replay after mutable preconditions change | **ADDRESSED** |
| Important | Dashboard Shanghai time | **ADDRESSED** |
| Important | Complete teacher task index | **ADDRESSED** |
| Important | Three-template cap | **ADDRESSED** |
| Minor | Lifecycle payload/reason validation | **ADDRESSED** |
| Minor | Raw T03 token response is non-cacheable | **ADDRESSED** |
| Minor | T04/T03 Shanghai display | **ADDRESSED** |
| Minor | Task evidence columns | **ADDRESSED** |
| Minor | Rolling seven-day label | **ADDRESSED** |
| Minor | Migration README | **ADDRESSED** |
| Minor | CI asset checks | **NOT ADDRESSED** |

### Critical: T04 stale response/action target — ADDRESSED

`openStudentDetail()` now increments a request sequence, aborts the previous
detail request, ignores superseded responses, and records the accepted student
and class context with the rendered detail
(`app/static/admin/classes.js:478`). Lifecycle routing uses
`detail.student_id` plus the captured `state.detailClassId`, rather than a
separately mutable selected-row value (`app/static/admin/classes.js:574`).

The regression test imports the production module, resolves student B before
student A out of order, and proves the drawer and unbind request both remain on
student B (`tests/test_web_roster_pages.py:1082`). This directly covers the
original destructive wrong-record scenario.

### Important: Import context — ADDRESSED

Roster changes call `updateImportLink()`, which rebuilds the import URL from the
currently selected class (`app/static/admin/classes.js:109`,
`app/static/admin/classes.js:333`). The import route accepts only a teacher-owned
class selection and defaults only when no `class_id` query was supplied
(`app/web.py:211`).

The production-module test changes the selector from class 1 to class 2 and
asserts the import link follows (`tests/test_web_roster_pages.py:1184`). The
server-rendered selected option is also covered.

### Important: Historical correction — ADDRESSED

Result generation and correction now share `_task_roster_condition()`, which
accepts active memberships plus memberships that became inactive after task
creation (`app/services/attendance.py:879`). Correction uses that predicate
(`app/services/attendance.py:1075`).

Tests cover both acceptance after task creation and rejection when inactive at
the exact task-creation boundary or earlier
(`tests/test_results.py:378`, `tests/test_results.py:419`).

### Important: Duplicate replay — ADDRESSED

Same-key terminal idempotency remains authoritative before mutable checks
(`app/services/attendance.py:651`). A previously successful task/student record
is now returned for a new key after task-state validation and before roster,
consent, template, or face processing (`app/services/attendance.py:684`).
`_write_success()` also rechecks the unique record under the immediate
transaction before mutable final preconditions
(`app/services/attendance.py:550`).

The consent-revocation regression proves a new key returns the original
`present` record with `20005`, `duplicate=true`, the original `checked_at`, and
no additional engine/attempt/record write (`tests/test_checkin.py:539`).

### Important: Dashboard Shanghai time — ADDRESSED

The dashboard now receives the server-side Shanghai display adapter
(`app/web.py:145`) and uses it for recent-task times
(`app/templates/admin/dashboard.html:422`). A stored UTC `01:00` renders as
Shanghai `09:00` under the regression test.

### Important: Complete task index — ADDRESSED

`/admin/tasks` now renders all tasks filtered by the authenticated teacher,
newest first, instead of redirecting to the six-item dashboard slice
(`app/web.py:166`). The page provides detail and new-task links.

The regression creates eight owned tasks, one other-teacher task, and verifies
all eight owned detail links are present while the other-teacher task is absent
(`tests/test_web_task_pages.py:153`).

### Important: Three-template cap — ADDRESSED

Teacher activation runs inside the existing immediate transaction and counts
active current-model templates before activating an inactive row. At three, it
returns `409/30004` without activating the fourth or writing audit
(`app/services/student_admin.py:165`).

The cap regression verifies the inactive template remains inactive and the
active count remains three (`tests/test_student_admin.py:970`). The enrollment
regression separately verifies re-enrollment supersedes all prior active rows and
leaves one active template.

### Minor: Lifecycle payload/reason validation — ADDRESSED

Lifecycle endpoints reject non-object JSON, JSON `null`, non-string reasons,
blank reasons, and over-120-character reasons with `10001`
(`app/routes/tasks.py:63`).

The matrix covers both end and cancel across five malformed payload forms and
asserts no lifecycle timestamp or audit row was written
(`tests/test_task_lifecycle.py:205`).

### Minor: Raw token `no-store` — ADDRESSED

The T03 enrollment-token response explicitly sets `Cache-Control: no-store`
around the raw bearer token (`app/routes/tokens.py:66`). The response header is
directly tested (`tests/test_student_identity.py:220`).

### Minor: T04/T03 Shanghai display — ADDRESSED

T04 timeline entries and T03 token expiry use the shared Shanghai formatter
(`app/static/admin/classes.js:459`,
`app/static/admin/classes.js:548`). Production-module tests use UTC `01:00` and
assert `09:00` for both surfaces (`tests/test_web_roster_pages.py:722`,
`tests/test_web_roster_pages.py:754`).

The exact-midnight edge below is a new display issue, not a failure of the
original UTC-offset correction.

### Minor: Task evidence columns — ADDRESSED

Task detail now renders similarity, latest error code, and latest request ID as
safe text nodes, with `--` placeholders for missing values
(`app/static/admin/tasks.js:406`). The HTML table includes both new columns.

The renderer tests cover populated and missing evidence
(`tests/test_web_task_pages.py:345`,
`tests/test_web_task_pages.py:402`). A remaining test-shape caveat is noted
below.

### Minor: Rolling seven-day label — ADDRESSED

Dashboard copy now says `近 7 天` and `汇总最近七天任务`, matching the rolling
window implementation (`app/templates/admin/dashboard.html:357`). The old
`本周任务` text is absent from the dashboard and its test.

### Minor: Migration README — ADDRESSED

`migrations/README.md:41` documents how to inspect for the `closed_at` column and
apply `migrations/2026-11-29_task_closed_at.sql`. Deployment documentation and
the top-level README remain consistent.

### Minor: CI asset checks — NOT ADDRESSED

The new CI loop iterates over glob results rather than an explicit expected asset
manifest:

```text
for asset in app/templates/admin/*.html app/static/admin/*.js; do
  test -f "$asset"
done
```

See `.github/workflows/backend-ci.yml:32`. If an expected module such as
`classes.js`, `tasks.js`, or `audit.js` is deleted, the glob simply no longer
contains it and the loop succeeds. The loop therefore verifies that whichever
matching files still exist are files, not that every required page/template asset
exists.

The full pytest suite currently has direct static-file tests that would catch
these deletions, so this is nonblocking in practice. The explicit CI fix still
needs a fixed filename list or manifest.

## New Findings

### Critical

None.

### Important

None.

### Minor 1: Exact Shanghai midnight renders as `24:00`

The shared formatter uses `hour12: false` without forcing the `h23` hour cycle
(`app/static/admin/app.js:4`). With the current ICU locale, a timestamp that is
exactly midnight in Shanghai renders as the following date at `24:00`.

Read-only Node reproduction:

```text
2026-11-29T16:00:00Z -> 2026-11-30 24:00
2026-11-29T15:59:00Z -> 2026-11-29 23:59
2026-11-29T01:00:00Z -> 2026-11-29 09:00
```

This affects the newly shared teacher time display. It is a presentation edge,
not a timezone-offset or data mutation defect. Use `hourCycle: "h23"` and add an
exact-midnight boundary test.

### Minor 2: Recognition-failure similarity test uses a production-impossible row

The evidence renderer test supplies `status: "recognition_failed"` together with
`similarity: 0.42` (`tests/test_web_task_pages.py:345`). Production
`attendance_rows()` projects `similarity` only from an `AttendanceRecord`; a row
with a record is forced to `present` (`app/services/attendance.py:996`,
`app/services/attendance.py:1015`). A real recognition-failed row without a
success record therefore has `similarity: null`, despite the failed
`AttendanceAttempt` retaining a score.

This does not negate the newly added table columns or the correctly surfaced
latest error code/request ID. It means the `42.0%` renderer assertion is not
end-to-end proof that failed-attempt similarity is available. If that evidence is
required, expose a separate `last_similarity` from the attempt and test it through
the attendance service.

## Regression Assessment

No new Critical or Important regression was found in the fix range.

The key mutation paths preserve ownership and transaction boundaries:

- T04 destructive actions use the rendered detail identity.
- Historical correction retains teacher and task ownership.
- Existing-record replay does not invoke biometric processing or create another
  attendance record.
- Template activation is serialized for SQLite by `BEGIN IMMEDIATE` and rejects
  a fourth active current-model template.
- Lifecycle validation leaves task and audit state unchanged on rejection.

## Browser Smoke Decision

The absence of a post-fix Chromium smoke is **not blocking for this scoped
integration merge**, but it remains advisable before release.

The implementation's statement that a Node DOM/promise harness is not a real
browser is accurate. I am not treating the harness as equivalent to browser
coverage. The nonblocking decision instead rests on:

- the critical race test imports the real production `classes.js`, drives its
  click handlers, resolves requests out of order, and inspects the resulting
  lifecycle URL;
- the class-import fix and both Shanghai display fixes likewise execute the real
  production modules rather than duplicated logic;
- server page routes, ownership, API mutations, lifecycle validation, and full
  result/evidence rendering are covered by the Flask suite;
- the existing Chromium smoke already covered login, import, task creation,
  results, QR, correction, XLSX, and audit, while this fix range does not change
  those upload/authentication/export contracts.

The remaining browser-specific risks are layout, focus, and engine differences.
Those are appropriate for a final release smoke, but no evidence suggests they
can reintroduce the original wrong-student mutation or another merge blocker.

## Verification Performed

Focused original and regression tests:

```text
29 passed, 169 deselected in 7.23s
```

Full suite with cache and bytecode writes disabled:

```text
311 passed in 78.54s (0:01:18)
```

JavaScript syntax checks:

```text
app.js       PASS
classes.js   PASS
tasks.js     PASS
dashboard.js PASS
audit.js     PASS
```

Additional checks:

```text
git diff --check f309416..d40e57c   PASS
```

The worktree remains unchanged apart from the pre-existing ignored
`.codegraph/`, `.cursor/`, `outputs/`, and `tools/` paths.

## Scope Note

The approved UI specification also calls for T03 roster search and
binding/template filters. That was recorded as a separate UI-spec gap in the
earlier whole-branch review but was not in the user's enumerated consolidated
re-review set and was explicitly left out of this fix report. It is not counted
as a regression in `f309416..d40e57c`, but it remains a broader teacher-Web UI
completion item.

## Final Verdict

**Approved.**

The original Critical and all six Important findings are addressed with
production-path tests. The remaining issues are a nonblocking CI manifest gap,
an exact-midnight display edge, and a verification-shape caveat; none warrants
another integration fix round before merge.
