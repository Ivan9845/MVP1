-- Передаёт внешнему Alembic SQL для хранения результата и ошибки выполнения Task.
-- Additive handoff for the existing separate Alembic project.
-- Run after stage4_tasks_upgrade.sql, which already adds created_by_user_id
-- (nullable users.id FK, ON DELETE SET NULL) and publication diagnostics.
-- Existing tasks keep NULL payloads: historical results cannot be reconstructed.
-- API startup never applies DDL. Production migrations are managed separately.
ALTER TABLE tasks ADD COLUMN result JSONB NULL;
ALTER TABLE tasks ADD COLUMN error TEXT NULL;
