# Сверяет модели с SQL-схемой и проверяет, что startup не создаёт таблицы.
import ast
import os
from pathlib import Path

import asyncpg
import pytest
from sqlalchemy import inspect, text
from sqlalchemy.engine import make_url

from app.auth.security import hash_password, issue_token
from app.db.models import Base, Store, StoreSelector, User

PROJECT_ROOT = Path(__file__).resolve().parents[1]


# Проверяет таблицы моделей, обязательные группы и M:N-связь магазинов с подборками.
def test_model_tables_and_many_to_many_relationship():
    assert {
        "groups",
        "stores",
        "store_selectors",
        "stores_store_selectors",
    } <= set(Base.metadata.tables)
    assert len(Base.metadata.tables) == 25
    for model in (Store, StoreSelector):
        group_column = model.__table__.c.group_id
        assert not group_column.nullable
        assert {foreign.target_fullname for foreign in group_column.foreign_keys} == {"groups.id"}
    association = Base.metadata.tables["stores_store_selectors"]
    assert set(association.primary_key.columns.keys()) == {"store_id", "store_selector_id"}
    assert {foreign.target_fullname for foreign in association.foreign_keys} == {
        "stores.id",
        "store_selectors.id",
    }
    assert all(foreign.ondelete == "CASCADE" for foreign in association.foreign_keys)
    assert Store.selectors.property.secondary is association
    assert StoreSelector.stores.property.secondary is association


# Проверяет отсутствие HTTP и верхних слоёв в импортах logic и db.
def test_business_and_model_modules_do_not_import_http_or_upper_layers():
    for layer in ("logic", "db"):
        for path in (PROJECT_ROOT / "app" / layer).rglob("*.py"):
            for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
                if isinstance(node, ast.Import):
                    imports = [alias.name for alias in node.names]
                elif isinstance(node, ast.ImportFrom):
                    imports = [node.module or ""]
                else:
                    continue
                for imported in imports:
                    assert not imported.startswith(("fastapi", "app.routes")), str(path)
                    if layer == "db":
                        assert not imported.startswith("app.logic"), str(path)


# Сверяет ручной SQL с моделями и проверяет отсутствие DDL при старте API.
async def test_manual_schema_matches_models_and_startup_does_not_create_tables(db, app, raw_client):
    client = raw_client
    schema = db.engine.get_execution_options()["schema_translate_map"][None]
    async with db.engine.begin() as connection:
        await connection.run_sync(Base.metadata.drop_all)
    async with app.router.lifespan_context(app):
        assert (await client.get("/health")).json() == {"status": "ok"}
        async with db.engine.connect() as connection:
            assert (
                await connection.scalar(
                    text(
                        "SELECT count(*) FROM information_schema.tables WHERE table_schema=:schema"
                    ),
                    {"schema": schema},
                )
                == 0
            )

    url = make_url(os.environ["TEST_DATABASE_URL"]).set(drivername="postgresql")
    raw_connection = await asyncpg.connect(
        dsn=url.render_as_string(hide_password=False), server_settings={"search_path": schema}
    )
    try:
        await raw_connection.execute((PROJECT_ROOT / "sql/schema.sql").read_text(encoding="utf-8"))
        group_id = await raw_connection.fetchval(
            "INSERT INTO groups(name) VALUES ('SQL bootstrap group') RETURNING id"
        )
        with pytest.raises(asyncpg.UniqueViolationError, match="uq_groups_name"):
            await raw_connection.execute("INSERT INTO groups(name) VALUES ('SQL bootstrap group')")
    finally:
        await raw_connection.close()

    # Сравнивает реальные таблицы, колонки, PK, индексы и FK с метаданными SQLAlchemy.
    def inspect_schema(connection):
        inspector = inspect(connection)
        assert set(inspector.get_table_names(schema=schema)) == set(Base.metadata.tables)
        for name, table in Base.metadata.tables.items():
            actual_columns = {
                column["name"]: (
                    column["nullable"],
                    column["type"].compile(dialect=connection.dialect),
                )
                for column in inspector.get_columns(name, schema=schema)
            }
            assert actual_columns == {
                column.name: (column.nullable, column.type.compile(dialect=connection.dialect))
                for column in table.columns
            }
            assert set(inspector.get_pk_constraint(name, schema=schema)["constrained_columns"]) == {
                column.name for column in table.primary_key.columns
            }
            assert {
                (index["name"], tuple(index["column_names"]), index["unique"])
                for index in inspector.get_indexes(name, schema=schema)
            } == {
                (index.name, tuple(column.name for column in index.columns), index.unique)
                for index in table.indexes
            }
            assert {
                (
                    tuple(foreign["constrained_columns"]),
                    foreign["referred_table"],
                    tuple(foreign["referred_columns"]),
                    foreign["options"].get("ondelete"),
                )
                for foreign in inspector.get_foreign_keys(name, schema=schema)
            } == {
                (
                    tuple(element.parent.name for element in foreign.elements),
                    foreign.referred_table.name,
                    tuple(element.column.name for element in foreign.elements),
                    foreign.ondelete,
                )
                for foreign in table.foreign_key_constraints
            }

    async with db.engine.connect() as connection:
        await connection.run_sync(inspect_schema)
    async with db.system_session() as session:
        operator = User(
            name="schema.operator",
            hash=await hash_password("test-schema-password"),
            is_admin=True,
            groups=[],
        )
        session.add(operator)
        await session.commit()
        client.headers["Authorization"] = "Bearer " + issue_token(
            operator.id, app.state.settings.jwt_secret.get_secret_value()
        )
    store = await client.post("/stores", json={"address": "SQL store", "group_id": group_id})
    assert store.status_code == 201, store.text
    selector = await client.post(
        "/stores/selector",
        json={"name": "SQL selector", "group_id": group_id, "stores": [store.json()["id"]]},
    )
    assert selector.status_code == 201, selector.text
    assert selector.json()["stores"] == [store.json()["id"]]
