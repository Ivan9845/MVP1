-- Передаёт внешнему Alembic SQL для проверки логинов и добавления их уникальности.
-- Handoff to the separate Alembic project; never run by API startup.
-- Inspect duplicate names first and reconcile them manually. Do not delete users
-- or silently rename accounts as part of enabling authentication.
SELECT name, count(*) FROM users GROUP BY name HAVING count(*) > 1;

-- Apply only after the duplicate query returns no rows. Existing data/hashes and
-- is_admin values are otherwise unchanged. Argon2 parameter upgrades happen on
-- login; unsupported legacy hashes require an explicit administrator password
-- reset. Schema migration never changes passwords.
CREATE UNIQUE INDEX uq_users_name ON users (name);
