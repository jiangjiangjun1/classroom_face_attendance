-- Apply only when attendance_idempotency already exists from the Task 3
-- Fix Round 1 schema and PRAGMA table_info reports no lease columns.
-- SQLite has no portable ADD COLUMN IF NOT EXISTS syntax.

BEGIN;

ALTER TABLE attendance_idempotency ADD COLUMN lease_token VARCHAR(64);
ALTER TABLE attendance_idempotency
    ADD COLUMN lease_expires_at DATETIME;

COMMIT;
