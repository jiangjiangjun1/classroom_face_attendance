-- Incremental upgrade for databases created before the final integration fix.
-- Fresh databases should use: python -m scripts.bootstrap

BEGIN;

ALTER TABLE class_student ADD COLUMN inactive_at DATETIME;

UPDATE class_student
SET is_active = 0,
    inactive_at = COALESCE(
        (
            SELECT student.updated_at
            FROM student
            WHERE student.id = class_student.student_id
        ),
        CURRENT_TIMESTAMP
    )
WHERE student_id IN (
    SELECT id
    FROM student
    WHERE status = 'removed'
);

COMMIT;
