-- Миграция уникальности имён товаров и файлов для внешнего проекта Alembic.
-- При наличии дубликатов согласуйте их обработку перед миграцией.
SELECT name, count(*) FROM products GROUP BY name HAVING count(*) > 1;
SELECT filename, count(*) FROM import_sources GROUP BY filename HAVING count(*) > 1;

-- Выполните изменения в одной транзакции после согласования дубликатов.
CREATE UNIQUE INDEX uq_products_name ON products (name);
CREATE UNIQUE INDEX uq_import_sources_filename ON import_sources (filename);
DROP INDEX IF EXISTS ix_products_name, ix_import_sources_filename;
