-- Выполнять одной транзакцией во внешнем Alembic-проекте.
ALTER TABLE stores ADD COLUMN rules_list_id INTEGER REFERENCES rules_lists (id) ON DELETE SET NULL;
CREATE INDEX ix_stores_rules_list_id ON stores (rules_list_id);

LOCK TABLE rules_lists IN ACCESS EXCLUSIVE MODE;

DO $$
BEGIN
    IF EXISTS (
        SELECT 1
        FROM rules_lists
        GROUP BY store_id
        HAVING COUNT(DISTINCT group_id) > 1
    ) THEN
        RAISE EXCEPTION 'A store has rule lists from different groups; resolve before migration';
    END IF;
END;
$$;

UPDATE stores AS store
SET rules_list_id = lists.first_id
FROM (
    SELECT store_id, MIN(id) AS first_id
    FROM rules_lists
    GROUP BY store_id
) AS lists
WHERE store.id = lists.store_id;

-- Несколько старых списков одной группы объединяются без изменения ID правил.
UPDATE rules AS rule
SET rules_list_id = store.rules_list_id
FROM rules_lists AS list
JOIN stores AS store ON store.id = list.store_id
WHERE rule.rules_list_id = list.id AND list.id <> store.rules_list_id;

ALTER TABLE rules_lists ADD COLUMN name TEXT;
UPDATE rules_lists SET name = 'Rules ' || gen_random_uuid()::text;
ALTER TABLE rules_lists ALTER COLUMN name SET NOT NULL;
ALTER TABLE rules_lists DROP COLUMN store_id;

-- В исходной схеме rules.rules_list_id уже использует ON DELETE CASCADE.
