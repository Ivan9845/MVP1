-- Передаёт внешнему Alembic SQL для инициатора задачи и диагностики публикации.
-- Handoff for the separate Alembic project. API startup never applies DDL.
-- Existing tasks have no known initiator; do not guess one or backfill owners.
ALTER TABLE tasks ADD COLUMN created_by_user_id INTEGER REFERENCES users(id) ON DELETE SET NULL;
CREATE INDEX ix_tasks_created_by_user_id ON tasks (created_by_user_id);
ALTER TABLE tasks ADD COLUMN dt_published TIMESTAMP WITH TIME ZONE;
ALTER TABLE tasks ADD COLUMN publish_error TEXT;
