# Database migrations

The application uses SQLAlchemy `create_all()` only when
`AUTO_CREATE_DB=true` for local development. Production deployments must set
`AUTO_CREATE_DB=false` and apply explicit migrations before starting the new
application version.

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

Back up the database before migration. Do not commit database files, backups,
face images, encrypted templates, model weights, or keys.
