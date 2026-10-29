-- Передаёт внешнему Alembic SQL для связи CSV-источника с задачей и итогом импорта.
-- Handoff to the existing separate Alembic project; never run by API startup.
-- Existing metadata-only sources remain type/task_id/imported_at = NULL.
ALTER TABLE import_sources ADD COLUMN type VARCHAR(100) NULL;
ALTER TABLE import_sources ADD COLUMN task_id INTEGER NULL REFERENCES tasks(id);
CREATE UNIQUE INDEX uq_import_sources_task_id ON import_sources (task_id);
ALTER TABLE import_sources ADD COLUMN imported_at TIMESTAMP WITH TIME ZONE NULL;
ALTER TABLE import_sources ADD COLUMN row_count INTEGER NOT NULL DEFAULT 0;
ALTER TABLE import_sources ADD CONSTRAINT ck_import_sources_row_count CHECK (row_count >= 0);
