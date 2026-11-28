# Создаёт и обновляет только локальную dev/test-схему, сохраняя существующие записи.
import asyncio

from sqlalchemy import func, inspect, select, text
from sqlalchemy.engine import make_url

from app.core.config import Settings
from app.core.db import Database
from app.db.models import (
    Base,
    Group,
    ImportSource,
    Product,
    Salesman,
    Store,
    StoreSelector,
    Tag,
    Task,
    User,
)


# Запрещает dev-команду для удалённой, production или неподходящей по имени БД.
def require_local_dev(database_url, environment: str) -> None:
    url = make_url(database_url) if isinstance(database_url, str) else database_url
    if (
        environment == "production"
        or url.host not in {"localhost", "127.0.0.1", "::1", "postgres"}
        or not (url.database or "").endswith(("_dev", "_test"))
    ):
        raise ValueError(
            "This command requires a local *_dev or *_test database and a non-production ENVIRONMENT"
        )
    if url.drivername != "postgresql+asyncpg":
        raise ValueError("Use the postgresql+asyncpg driver")


# Идемпотентно создаёт и обновляет локальную dev/test-схему без удаления записей.
async def create_schema(settings: Settings) -> None:
    require_local_dev(settings.database_url, settings.environment)
    database = Database(settings.database_url, schema=settings.database_schema)
    try:
        async with database.engine.begin() as connection:
            await connection.run_sync(Base.metadata.create_all)
            # Explicit local-dev upgrade only; API startup never alters tables.
            await connection.execute(
                text(
                    "ALTER TABLE tasks ADD COLUMN IF NOT EXISTS created_by_user_id INTEGER REFERENCES users(id) ON DELETE SET NULL"
                )
            )
            await connection.execute(
                text(
                    "ALTER TABLE tasks ADD COLUMN IF NOT EXISTS dt_published TIMESTAMP WITH TIME ZONE"
                )
            )
            await connection.execute(
                text("ALTER TABLE tasks ADD COLUMN IF NOT EXISTS publish_error TEXT")
            )
            await connection.execute(
                text("ALTER TABLE tasks ADD COLUMN IF NOT EXISTS result JSONB")
            )
            await connection.execute(text("ALTER TABLE tasks ADD COLUMN IF NOT EXISTS error TEXT"))
            task_index = next(
                index
                for index in Task.__table__.indexes
                if index.name == "ix_tasks_created_by_user_id"
            )
            await connection.run_sync(lambda sync: task_index.create(sync, checkfirst=True))
            await connection.execute(
                text("ALTER TABLE import_sources ADD COLUMN IF NOT EXISTS type VARCHAR(100)")
            )
            await connection.execute(
                text(
                    "ALTER TABLE import_sources ADD COLUMN IF NOT EXISTS task_id INTEGER REFERENCES tasks(id)"
                )
            )
            await connection.execute(
                text(
                    "ALTER TABLE import_sources ADD COLUMN IF NOT EXISTS imported_at TIMESTAMP WITH TIME ZONE"
                )
            )
            await connection.execute(
                text(
                    "ALTER TABLE import_sources ADD COLUMN IF NOT EXISTS row_count INTEGER NOT NULL DEFAULT 0"
                )
            )
            source_index = next(
                index
                for index in ImportSource.__table__.indexes
                if index.name == "uq_import_sources_task_id"
            )
            await connection.run_sync(lambda sync: source_index.create(sync, checkfirst=True))
            checks = await connection.run_sync(
                lambda sync: inspect(sync).get_check_constraints("import_sources")
            )
            if not any(check["name"] == "ck_import_sources_row_count" for check in checks):
                await connection.execute(
                    text(
                        "ALTER TABLE import_sources ADD CONSTRAINT ck_import_sources_row_count CHECK (row_count >= 0)"
                    )
                )
            duplicates = await connection.execute(
                select(User.name).group_by(User.name).having(func.count() > 1)
            )
            if duplicates.first() is not None:
                raise ValueError(
                    "Duplicate usernames require manual reconciliation before enabling authentication"
                )
            index = next(index for index in User.__table__.indexes if index.name == "uq_users_name")
            await connection.run_sync(lambda sync: index.create(sync, checkfirst=True))
            for column, index_name in (
                (Product.name, "uq_products_name"),
                (ImportSource.filename, "uq_import_sources_filename"),
                (Group.name, "uq_groups_name"),
                (Salesman.name, "uq_salesmen_name"),
                (StoreSelector.name, "uq_store_selectors_name"),
                (Store.address, "uq_stores_address"),
                (Tag.name, "uq_tags_name"),
            ):
                duplicate = await connection.scalar(
                    select(column).group_by(column).having(func.count() > 1).limit(1)
                )
                if duplicate is not None:
                    raise ValueError(
                        f"Duplicate {column.class_.__tablename__}.{column.key} values "
                        "require manual reconciliation before enabling uniqueness"
                    )
                index = next(
                    index for index in column.class_.__table__.indexes if index.name == index_name
                )
                await connection.run_sync(lambda sync: index.create(sync, checkfirst=True))
            await connection.execute(
                text(
                    "DROP INDEX IF EXISTS ix_products_name, ix_import_sources_filename, "
                    "ix_salesmen_name, ix_store_selectors_name, ix_stores_address, ix_tags_name"
                )
            )
    finally:
        await database.dispose()


# Запускает явную dev-команду создания и обновления схемы PostgreSQL.
def main() -> None:
    asyncio.run(create_schema(Settings()))
    print("Development tables created. Existing tables and records were preserved.")


if __name__ == "__main__":
    main()
