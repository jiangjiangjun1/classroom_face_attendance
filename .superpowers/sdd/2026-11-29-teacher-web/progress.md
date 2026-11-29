# SDD ledger — plan: docs/superpowers/plans/2026-11-29-teacher-web.md

## Pre-flight Scan

| Shared interface | Producer | Consumer | Finding | Ruling |
|---|---|---|---|---|
| `AttendanceTask.closed_at` / `task_state` | Task 1 | Tasks 6-7 and check-in | Explicit end must be distinguishable from server-time close | Keep `closed_at` in Task 1 and test check-in rejection |
| Roster list status summary | Task 3 | Task 6 T03 page | Per-student detail requests would create avoidable N+1 behavior | Extend roster response with bulk-derived summary fields |
| `StudentAdminNotFound` / `StudentAdminConflict` | Task 3 | Task 4 routes | Action routes need stable error mapping | Define both exceptions in Task 3 before use |
| `/api/v1/classes/.../students/...` actions | Task 4 | Task 6 T04 drawer | UI must not invent unavailable controls | T04 and Actions 4 ship together |
| `/api/v1/tasks/<id>/end` and `/cancel` | Task 1 | Task 7 detail page | UI lifecycle actions must be truthful | T04 task buttons are reached through Task 7 |
| Audit filter contract | Task 8 | Task 8 page | Query/date/actor filtering is required by T10 | Add API filters before rendering audit page |
| Jinja shell and CSRF meta | Task 5 | Tasks 6-8 | All page JS depends on one API/CSRF convention | Finish and review Task 5 before any page task |
| Dashboard aggregate | Task 6 | Task 6 dashboard | New public JSON endpoint is unnecessary | Use a server-side adapter over existing attendance services |

All tasks are sequential because later page tasks consume earlier backend and
shell contracts. No plan conflict remains after the scan.

Baseline before Task 1: `5f2700e`, full suite expected green from the merged
backend baseline.

## Execution

Task 1: in progress (base `5f2700e`)
Baseline: `.venv/bin/python -m pytest -q` -> `126 passed in 42.04s`.
Task 1: prior dispatch abandoned before edits because it violated the leaf-agent
rule and spawned unrelated descendants. All descendants were interrupted; no
files or commits were produced. Fresh dispatch required.
Task 1: complete (commits 5f2700e..1d15760, review clean; full suite 140 passed)
Task 1: minor (deferred): add direct cancel-after-cancel, anonymous-route and
valid-120-character boundary coverage; final review will triage.
Task 2: in progress (base 1d15760)
Task 2: fix round 1/5 (2 Important open: null/non-object input validation and
IntegrityError-to-409 mapping; 3 Minor test gaps; commit 209f108)
Task 2: fix round 1/5 (5 addressed, 0 open; commits 209f108..90074c4)
Task 2: complete (commits 1d15760..90074c4, review clean; full suite 170 passed)
Task 3: in progress (base 90074c4)
Task 3: fix round 1/5 (2 Important open: current-consent version and inactive
class scope; 1 Minor: real face_template audit timeline; initial commit 27c45fd)
Task 3: fix round 1/5 (3 addressed, 0 open; commits 27c45fd..0d5c0bf)
Task 3: complete (commits 90074c4..0d5c0bf, review clean; full suite 179 passed)
Task 4: in progress (base 0d5c0bf)
Task 4: fix round 1/5 (1 Important: anonymous access matrix; 4 Minor:
token rotation/one-time integration/revoked-consent test/no-store; commit 38c6756)
Task 4: fix round 1/5 (5 addressed, 0 open; commits 38c6756..fc5300c)
Task 4: complete (commits 0d5c0bf..fc5300c, review clean; full suite 231 passed)
Task 5: in progress (base fc5300c)
Task 5: complete (commits fc5300c..a51dbd8, review clean; full suite 240 passed)
Task 6: in progress (base a51dbd8)
Task 6: complete (commits a51dbd8..a6d4e04, full suite 250 passed; final review pending)
Task 6: fix round 1/5 (5 addressed, 2 open Minor: T04 request ID and
grouped lifecycle-action lock; commit 7db676a)
Task 6: fix round 2/5 (2 addressed, 0 open; commit 1c65e1f; scoped re-review
pending)
Task 6: complete (commits a51dbd8..1c65e1f, scoped re-review Approved; full
suite 285 passed after Task 8 fix)
Task 7: in progress (base a6d4e04)
Task 7: complete (commits a6d4e04..79675e0, full suite 260 passed; final review pending)
Task 7: fix round 1/5 (4 addressed, 0 open; commit 7db676a; 43 targeted tests
passed; independent re-review Approved)
Task 7: complete (commits a6d4e04..7db676a, review clean; full suite 279 passed
before Task 8 fix)
Task 8: in progress (base 79675e0)
Task 8: fix round 1/5 (3 Important and 2 Minor addressed, 0 open; commit
5da2f5a; audit/privacy 24 passed; full suite 285 passed; scoped re-review
pending)
Task 8: complete (commits 79675e0..5da2f5a, scoped re-review Approved; focused
audit page 15 passed; full suite 285 passed)
Task 9: in progress (base 1c65e1f)
Task 9: fix round 1/5 (2 Important + 3 Minor addressed, 0 open; commit f309416;
browser smoke real Chromium passed; full suite 287 passed; scoped re-review
Approved)
Task 9: complete (commits 1c65e1f..f309416, review clean; full suite 287 passed;
real browser and XLSX evidence recorded)

Final integration review: Needs fixes at f309416 (1 Critical: T04 stale response
can target another student; 6 Important: stale import context, historical-row
correction, duplicate replay after consent change, UTC dashboard time, complete
task index, three-template cap)
Final integration fix wave: complete (base f309416; implementation commit
57f80c3; full suite 311 passed; report added; independent re-review pending)
Final integration fix wave: independently re-reviewed and Approved (implementation
57f80c3, evidence d40e57c; all original Critical and 6 Important findings closed;
full suite 311 passed)
Final integration minors (deferred): explicit CI expected-asset manifest instead
of glob; exact Asia/Shanghai midnight can format as 24:00; recognition-failure
test uses a production-impossible similarity shape. Scoped reviewer classified
all as nonblocking.
Remote CI Node compatibility fix: complete (commit 534b0fe; focused 38 passed,
full suite 312 passed, scoped re-review Approved; no production code changed)
