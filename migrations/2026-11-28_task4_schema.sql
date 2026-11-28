-- Fresh-database schema for the Task 3 idempotency table and Task 4 privacy
-- requests. Run this before enabling check-in or privacy APIs when
-- AUTO_CREATE_DB=false.

BEGIN;

CREATE TABLE IF NOT EXISTS attendance_idempotency (
    id INTEGER NOT NULL PRIMARY KEY,
    task_id INTEGER NOT NULL REFERENCES attendance_task(id),
    student_id INTEGER NOT NULL REFERENCES student(id),
    idempotency_key VARCHAR(64) NOT NULL,
    state VARCHAR(16) NOT NULL,
    attempt_id INTEGER REFERENCES attendance_attempt(id),
    response_code INTEGER,
    response_message TEXT,
    response_status VARCHAR(40),
    response_http_status INTEGER,
    response_duplicate BOOLEAN,
    checked_at DATETIME,
    similarity FLOAT,
    model_version VARCHAR(80),
    source VARCHAR(32),
    lease_token VARCHAR(64),
    lease_expires_at DATETIME,
    created_at DATETIME NOT NULL,
    completed_at DATETIME,
    CONSTRAINT uq_attendance_idempotency_scope
        UNIQUE (task_id, student_id, idempotency_key)
);

CREATE INDEX IF NOT EXISTS ix_attendance_idempotency_task_id
    ON attendance_idempotency (task_id);
CREATE INDEX IF NOT EXISTS ix_attendance_idempotency_student_id
    ON attendance_idempotency (student_id);

CREATE TABLE IF NOT EXISTS privacy_request (
    id INTEGER NOT NULL PRIMARY KEY,
    student_id INTEGER NOT NULL REFERENCES student(id),
    request_type VARCHAR(32) NOT NULL,
    status VARCHAR(24) NOT NULL,
    reason VARCHAR(500),
    templates_deleted INTEGER NOT NULL DEFAULT 0,
    consent_revoked INTEGER NOT NULL DEFAULT 0,
    identities_deleted INTEGER NOT NULL DEFAULT 0,
    enrollment_tokens_deleted INTEGER NOT NULL DEFAULT 0,
    requested_at DATETIME NOT NULL,
    completed_at DATETIME
);

CREATE INDEX IF NOT EXISTS ix_privacy_request_student_id
    ON privacy_request (student_id);
CREATE INDEX IF NOT EXISTS ix_privacy_request_status
    ON privacy_request (status);
CREATE INDEX IF NOT EXISTS ix_privacy_request_requested_at
    ON privacy_request (requested_at);

COMMIT;
