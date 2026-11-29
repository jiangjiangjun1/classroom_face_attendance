# Database migrations

The application uses SQLAlchemy `create_all()` only when
`AUTO_CREATE_DB=true` for local development. Production deployments must set
`AUTO_CREATE_DB=false`. Fresh installations use the complete, idempotent
bootstrap command:

```bash
python -m scripts.bootstrap
```

This creates the current full schema and the configured initial teacher without
depending on `AUTO_CREATE_DB`. Run `python -m scripts.bootstrap_teacher` when
only the teacher needs to be created or repaired. Health refuses an empty or
partially migrated schema.

For a database created before Task 3/4:

```bash
sqlite3 instance/attendance.db < migrations/2026-11-28_task4_schema.sql
```

If `attendance_idempotency` already exists from the Task 3 Fix Round 1 schema,
first inspect it:

```bash
sqlite3 instance/attendance.db 'PRAGMA table_info(attendance_idempotency);'
```

Only when `lease_token` and `lease_expires_at` are absent, apply:

```bash
sqlite3 instance/attendance.db \
  < migrations/2026-11-28_task3_idempotency_round1_upgrade.sql
```

For a database that predates the final membership lifecycle column, apply:

```bash
sqlite3 instance/attendance.db \
  < migrations/2026-11-28_final_integration.sql
```

For a database created before explicit teacher task close support, check
`attendance_task` first and apply the `closed_at` migration only when the column
is absent:

```bash
sqlite3 instance/attendance.db 'PRAGMA table_info(attendance_task);'
sqlite3 instance/attendance.db \
  < migrations/2026-11-29_task_closed_at.sql
```

Back up the database before migration. Do not commit database files, backups,
face images, encrypted templates, model weights, or keys.
