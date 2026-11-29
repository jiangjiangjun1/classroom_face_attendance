# Teacher Web Task 9 Execution Log

Date: 2026-11-29

Branch: `codex/teacher-web-prd`

Starting commit: `1c65e1f`

Task 9 was executed in the existing worktree without changing application
behavior. The intended commit contains only:

- `README.md`
- `docs/API.md`
- `docs/DEPLOYMENT.md`
- `docs/execution/2026-11-29-teacher-web-log.md`
- `.github/workflows/backend-ci.yml`

Pre-existing untracked `.codegraph/`, `.cursor/`, `outputs/`, and `tools/`
directories were not modified or staged.

## Local seeded application

A disposable SQLite database and local-only values were created under
`/tmp/classroom-face-task9.RYx8aP`. The local URL was:

```text
http://127.0.0.1:5051/admin/login
```

The bootstrap used disposable test-only environment values, with secrets
supplied through shell variables rather than recorded here:

```bash
APP_ENV=development \
SECRET_KEY="$TASK9_SESSION_KEY" \
DATABASE_URL="sqlite:////tmp/classroom-face-task9.RYx8aP/attendance.db" \
AUTO_CREATE_DB=false \
TEACHER_USERNAME=task9-teacher \
TEACHER_PASSWORD="$TASK9_TEACHER_PASSWORD" \
TEACHER_MUST_CHANGE_PASSWORD=false \
WECHAT_MODE=mock \
WECHAT_ALLOW_MOCK=true \
ENROLLMENT_TOKEN_HASH_KEY="$TASK9_TOKEN_KEY" \
ENROLLMENT_TOKEN_TTL_SECONDS=600 \
CONSENT_NOTICE_VERSION=2026-11-28-v1 \
FACE_ENGINE=mock \
FACE_ALLOW_MOCK=true \
FACE_MODEL_VERSION=mock-v1 \
TEMPLATE_AES_KEY="$TASK9_TEMPLATE_KEY" \
SESSION_COOKIE_SECURE=false \
.venv/bin/python -m scripts.bootstrap
```

Two empty classes were seeded only to exercise class selection:

```text
Task 9 Smoke Class A (T9-A, id=1)
Task 9 Smoke Class B (T9-B, id=2)
```

A two-row safe fixture workbook was generated at
`/tmp/classroom-face-task9.RYx8aP/two-student-roster.xlsx` using `openpyxl`:

```text
学号          姓名
SMOKE-0001    测试学生甲
SMOKE-0002    测试学生乙
```

The development server was started with:

```bash
APP_ENV=development \
SECRET_KEY="$TASK9_SESSION_KEY" \
DATABASE_URL="sqlite:////tmp/classroom-face-task9.RYx8aP/attendance.db" \
AUTO_CREATE_DB=false \
TEACHER_USERNAME=task9-teacher \
TEACHER_PASSWORD="$TASK9_TEACHER_PASSWORD" \
TEACHER_MUST_CHANGE_PASSWORD=false \
WECHAT_MODE=mock \
WECHAT_ALLOW_MOCK=true \
ENROLLMENT_TOKEN_HASH_KEY="$TASK9_TOKEN_KEY" \
ENROLLMENT_TOKEN_TTL_SECONDS=600 \
CONSENT_NOTICE_VERSION=2026-11-28-v1 \
FACE_ENGINE=mock \
FACE_ALLOW_MOCK=true \
FACE_MODEL_VERSION=mock-v1 \
TEMPLATE_AES_KEY="$TASK9_TEMPLATE_KEY" \
SESSION_COOKIE_SECURE=false \
.venv/bin/flask --app wsgi:app run \
  --host 127.0.0.1 --port 5051 --no-debugger --no-reload
```

## Real-browser smoke

Tooling: the installed Playwright CLI skill wrapper, using a real Chromium
browser session.

```bash
PWCLI=/Users/jiangjiang/.codex/skills/playwright/scripts/playwright_cli.sh
"$PWCLI" --session task9 open http://127.0.0.1:5051/admin/login
"$PWCLI" --session task9 snapshot
```

Observed flow:

1. Opened `/admin/login` and logged in as `task9-teacher` with the disposable
   local password. The browser navigated to `http://127.0.0.1:5051/admin`.
2. Opened the class page. It initially selected class B (`class_id=2`). The
   browser selected class A (`class_id=1`), and the page URL changed to
   `http://127.0.0.1:5051/admin/classes?class_id=1`.
3. Opened the import page, selected class A in its class selector, selected the
   two-student XLSX fixture, and submitted the browser form. The page reported:
   `导入完成 / 新增 2 名学生，跳过 0 名已在班级中的学生。`
4. Returned to class A. The roster showed both fixture students, both initially
   unbound, unauthorized, and without a template.
5. Opened the first student's T04 detail drawer. It loaded the correct name and
   student number, class, binding/consent status, template count, timeline, and
   reason-required lifecycle controls.
6. Opened `/admin/tasks/new`, selected class A, entered
   `Task 9 Browser Smoke Course`, and published the task. The page showed task ID
   `1` and public ID `uFxXJQlWUPfQGKKl6cH9p4ZlKVNPdgZM`.
7. Opened `/admin/tasks/1`. The result page showed an expected count of 2 and
   both roster students. Neither student had consent, so both appeared as
   `未授权` (`consent_missing`), not as missing roster rows.
8. Opened the T08 QR dialog. The browser then fetched the QR endpoint in the
   authenticated browser session:

   ```text
   HTTP 200
   Content-Type: image/svg+xml; charset=utf-8
   SVG prefix: <?xml version='1.0' encoding='UTF-8'?><svg ...
   ```

9. Opened one correction for `测试学生甲`, changed the target to `present`, and
   entered `现场核验，网络异常后人工补签`. Accepted the browser confirmation.
   The page reported `测试学生甲 的考勤状态已更正。`, displayed `已签到`, source
   `教师更正`, the adjustment reason, and an attendance summary of 1 present.
10. Clicked `导出 Excel`. The browser downloaded:

    ```text
    考勤_1_uFxXJQlWUPfQGKKl6cH9p4ZlKVNPdgZM.xlsx
    ```

11. Validated the downloaded workbook with `openpyxl.load_workbook`. The active
    sheet was `考勤结果` and contained one header plus two student rows. It
    showed `SMOKE-0001 / 测试学生甲 / 已签到 / present / manual` with the
    correction reason and `SMOKE-0002 / 测试学生乙 / 未同意 /
    consent_missing`.
12. Opened `/admin/audit`. The page displayed 4 audit rows, 0 privacy requests,
    all configured audit filters, and redacted detail markers. Observed events
    included `attendance.adjust`, `attendance.exported`, and
    `attendance.results_viewed`; the original-image column showed `不展示`.

Workbook validation command:

```bash
.venv/bin/python - <<'PY'
from openpyxl import load_workbook
from pathlib import Path

path = Path(
    "/tmp/classroom-face-task9.RYx8aP/playwright-cli-artifacts/"
    "考勤-1-uFxXJQlWUPfQGKKl6cH9p4ZlKVNPdgZM.xlsx"
)
workbook = load_workbook(path, read_only=True, data_only=True)
worksheet = workbook.active
rows = list(worksheet.iter_rows(values_only=True))
print(worksheet.title, len(rows))
for row in rows:
    print(row)
PY
```

Observed workbook result:

```text
考勤结果 3
('学号', '姓名', '考勤状态', '状态代码', ...)
('SMOKE-0001', '测试学生甲', '已签到', 'present', 'manual', ...)
('SMOKE-0002', '测试学生乙', '未同意', 'consent_missing', None, ...)
```

The current audit page reported no browser console messages. The initial login
page reported one `favicon.ico` HTTP 404 console error; it did not block the
smoke flow.

One Task 6 interaction risk was observed during the original smoke:
after selecting class A on `/admin/classes`, the `导入 Excel` link still carried
the initially selected class B query value. The import page also opened without
that query value preselected. The smoke continued by selecting class A in the
import form and verified the import there. This remaining UI context issue
was subsequently fixed in the final integration fix wave below.

## Final verification evidence

The required checks were run after the documentation and CI edits:

```bash
.venv/bin/python -m pytest -q
```

Observed result:

```text
287 passed in 70.77s (0:01:10)
```

```bash
.venv/bin/python -m compileall -q app scripts
.venv/bin/python -m pip check
```

Observed result: compilation completed with exit code 0 and pip reported
`No broken requirements found.`

```bash
git diff --check
```

Observed result: exit code 0 with no output.

```bash
git ls-files | rg -i \
  '\.(db|db-wal|db-shm|sqlite|sqlite3|sqlite-wal|sqlite-shm|pem|key|pt|pth|jpg|jpeg|png|webp)$'
```

Observed result: no matching tracked paths. The check also ran in a conditional
form that prints `No tracked database, key, model-weight, or raster-image
artifacts.` and exits 0 when the filtered list is empty.

```bash
test -f app/templates/admin/base.html
test -f app/static/admin/app.css
test -f app/static/admin/app.js
```

Observed result: all three required teacher-Web static assets are present.

The Flask `url_map` was compared against `docs/API.md`. All 40 `/api/v1` routes
were found in the documentation after normalizing Flask converter placeholders;
all `/admin` page/QR routes and `/static/admin/...` assets were accounted for.
The documentation explicitly says `T04 is implemented` and describes `T11
privacy settings` as a future requirement.

Task 9 implementation evidence is complete. Review status is pending controller
review; this log is not a review approval.

## Task 9 documentation fixes

The review findings were addressed without changing application code or tests:

- Replaced the sequential check-in list with the observable route/service
  precedence. The revised contract records request-shape checks before task
  lookup, terminal idempotency replay before task-state re-evaluation, and image
  content validation before model/template checks.
- Documented the results roster rule in `docs/API.md` and `README.md`: current
  active memberships plus memberships inactive only after task creation;
  memberships already inactive at task creation are excluded.
- Corrected the workbook validation command to the persisted browser artifact at
  `/tmp/classroom-face-task9.RYx8aP/playwright-cli-artifacts/`.
- Removed the claim that XLSX includes summary tallies. The contract now states
  that the workbook has one header and one row per included student.
- Documented roster import reactivation: inactive memberships are reactivated and
  counted as imported, while existing active memberships are skipped.

Read-only consistency evidence:

- An inline Python assertion check compared the corrected documentation with the
  check-in route/service order, the attendance-results roster predicate, the
  roster-import reactivation branch, and the exporter layout.
- `git diff --check` completed with exit code 0 and no output.
- The existing workbook artifact at
  `/tmp/classroom-face-task9.RYx8aP/playwright-cli-artifacts/考勤-1-uFxXJQlWUPfQGKKl6cH9p4ZlKVNPdgZM.xlsx`
  was reopened read-only. Its `考勤结果` sheet has 18 columns and 3 rows: one
  header plus the observed `present/manual` and `consent_missing` student rows.

Observed consistency result:

```text
PASS: check-in precedence, roster scope, import reactivation, XLSX shape, and persisted artifact agree with documentation
```

The browser smoke was not rerun for this documentation-only fix; the evidence
above cites the existing browser artifacts and the previously observed checks.

## Final integration fix wave

The whole-branch review findings were addressed after Task 9:

- T04 detail requests are sequenced and aborted. Lifecycle actions use the
  identity in the rendered detail, including class context, so an out-of-order
  response cannot make a destructive action target another student.
- The class-page import link follows client-side class selection, and
  `/admin/classes/import?class_id=...` preselects only a valid teacher-owned class.
- Manual correction uses the same task-time roster predicate as results.
- A new check-in idempotency key returns the existing successful record after
  task-state validation but before mutable roster, consent, template, and face
  checks.
- `/admin/tasks` is a complete teacher-owned task index instead of a dashboard
  redirect. The recent-six dashboard remains a summary only.
- Teacher activation rejects a fourth active template for the current model
  version with a transactional HTTP `409`; re-enrollment retains superseded rows
  as non-active history and leaves one current active template.
- Dashboard times, T04 timeline times, T03 token expiry, and task evidence times
  use the `Asia/Shanghai` display path. Dashboard rolling-window labels say
  `近 7 天`.
- Lifecycle routes reject non-object JSON and non-string/null reasons. The raw
  T03 token response is `Cache-Control: no-store`.
- Task detail displays similarity, latest error code, and latest request ID as
  safe text nodes.
- CI checks every teacher page template and JavaScript module. The
  `2026-11-29_task_closed_at.sql` migration is listed in `migrations/README.md`.

This section records implementation scope only. It is not a new browser smoke or
a final re-review approval.

## CI Node compatibility fix

GitHub backend-ci run `46213696310` / job `141192848271` passed
`deployment-smoke`, but 11 teacher-Web behavior tests failed because the
Ubuntu-preinstalled Node rejected the experimental default-type module option
(`11 failed, 300 passed`).

The behavior-test helpers now copy the production entrypoint and `app.js` into
a temporary directory containing `{"type":"module"}`, write the harness as a
native `.mjs` file, and run only `node harness.mjs`. This executes the real
JavaScript modules without a frontend build or any Node CLI compatibility
flags. A focused regression test asserts the subprocess command is exactly
`["node", "harness.mjs"]`; this check is independent of local Node 20.14.0,
which masks the remote option failure.

Observed verification:

- Focused teacher-Web behavior suites: `38 passed in 7.48s`.
- Full suite: `312 passed in 86.69s`.
- Staged `node --check` passed for `app.js`, `audit.js`, `classes.js`,
  `dashboard.js`, and `tasks.js`.
- Repository-wide search for the removed experimental option returned no
  matches.
