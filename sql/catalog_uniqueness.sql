-- Добавляет уникальность имён справочников и адресов магазинов через внешний Alembic.
-- Запросы показывают дубликаты, которые нужно обработать перед применением индексов.
SELECT name, count(*) FROM groups GROUP BY name HAVING count(*) > 1;
SELECT name, count(*) FROM salesmen GROUP BY name HAVING count(*) > 1;
SELECT name, count(*) FROM store_selectors GROUP BY name HAVING count(*) > 1;
SELECT address, count(*) FROM stores GROUP BY address HAVING count(*) > 1;
SELECT name, count(*) FROM tags GROUP BY name HAVING count(*) > 1;

-- Применяйте изменения в одной транзакции. uq_users_name создан на этапе 3.
CREATE UNIQUE INDEX uq_groups_name ON groups (name);
CREATE UNIQUE INDEX uq_salesmen_name ON salesmen (name);
CREATE UNIQUE INDEX uq_store_selectors_name ON store_selectors (name);
CREATE UNIQUE INDEX uq_stores_address ON stores (address);
CREATE UNIQUE INDEX uq_tags_name ON tags (name);
DROP INDEX IF EXISTS ix_salesmen_name, ix_store_selectors_name, ix_stores_address, ix_tags_name;
