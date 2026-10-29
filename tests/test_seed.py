# Проверяет demo-seed, его повторяемость, ограничения dev-команд и связи моделей.
import pytest
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError

from app.auth.security import verify_password
from app.db.models import (
    Base,
    Group,
    ImportSource,
    Product,
    Sale,
    Salesman,
    Store,
    StoreSelector,
    Task,
    User,
)
from scripts.create_schema import require_local_dev
from scripts.seed_demo import COUNTS, seed_demo

DEMO_PASSWORD = "test-seed-user-password"
ADMIN_PASSWORD = "test-seed-admin-password"


# Возвращает количество записей во всех таблицах изолированной тестовой схемы.
async def counts(db):
    async with db.system_session() as session:
        return {
            name: await session.scalar(select(func.count()).select_from(table))
            for name, table in Base.metadata.tables.items()
        }


# Проверяет размеры seed, связи, Argon2-хеши и отсутствие повторного заполнения.
async def test_seed_counts_all_associations_password_hashes_and_idempotency(db):
    async with db.system_session() as session:
        group = Group(name="User-owned group")
        session.add(group)
        await session.flush()
        store = Store(address="User-owned store", group_id=group.id)
        session.add(store)
        await session.commit()
        store_id = store.id
    first = await seed_demo(
        db, seed=42, environment="test", password=DEMO_PASSWORD, admin_password=ADMIN_PASSWORD
    )
    assert first["created"]
    created_counts = await counts(db)
    for name, expected in COUNTS.items():
        assert created_counts[name] == expected + (1 if name in {"groups", "stores"} else 0)
    for name, table in Base.metadata.tables.items():
        if name.endswith(("_tags", "_tasks")) or name in {
            "groups_users",
            "sales_stores",
            "stores_store_selectors",
        }:
            assert created_counts[name] > 0
            assert len(table.primary_key.columns) == 2
    second = await seed_demo(
        db, seed=99, environment="test", password=DEMO_PASSWORD, admin_password=ADMIN_PASSWORD
    )
    assert not second["created"] and second["seed"] == 42
    assert await counts(db) == created_counts
    async with db.system_session() as session:
        assert (await session.get(Store, store_id)).address == "User-owned store"
        users = list(await session.scalars(select(User)))
        assert {user.is_admin for user in users} == {False, True}
        assert all(DEMO_PASSWORD not in user.hash for user in users)
        assert len({user.hash for user in users}) == 20
        assert all(user.hash.startswith("$argon2") for user in users)
        assert (await verify_password(DEMO_PASSWORD, users[0].hash))[0]
        assert set(await session.scalars(select(Task.status))) == {
            "created",
            "failed",
            "successful",
        }
        assert (
            await session.scalar(
                select(func.count()).select_from(Task).where(Task.dt_lastupdate < Task.dt_create)
            )
            == 0
        )
        assert (
            await session.scalar(
                select(func.count())
                .select_from(Sale)
                .join(ImportSource)
                .where(Sale.dt > ImportSource.dt)
            )
            == 0
        )
        for model in (Store, Product, Sale, Salesman):
            table = Base.metadata.tables[f"{model.__tablename__}_tasks"]
            assert (
                await session.scalar(
                    select(func.count())
                    .select_from(Task)
                    .join(table)
                    .join(model)
                    .where(Task.group_id != model.group_id)
                )
                == 0
            )


# Проверяет воспроизводимость несекретных demo-значений в новой схеме.
async def test_seed_reproduces_nonsecret_values_in_a_fresh_schema(db):
    # Сохраняет несекретные demo-значения для сравнения повторного создания набора.
    async def snapshot():
        async with db.system_session() as session:
            return {
                "stores": list(await session.scalars(select(Store.address).order_by(Store.id))),
                "products": list(
                    await session.execute(
                        select(Product.name, Product.group_id, Product.store_selector_id).order_by(
                            Product.id
                        )
                    )
                ),
                "sales": list(
                    await session.execute(
                        select(Sale.dt, Sale.product_id, Sale.import_source_id).order_by(Sale.id)
                    )
                ),
            }

    await seed_demo(
        db, seed=42, environment="test", password=DEMO_PASSWORD, admin_password=ADMIN_PASSWORD
    )
    first = await snapshot()
    # Only this fixture's unique disposable schema is reset, never shared data.
    async with db.engine.begin() as connection:
        await connection.run_sync(Base.metadata.drop_all)
        await connection.run_sync(Base.metadata.create_all)
    await seed_demo(
        db, seed=42, environment="test", password=DEMO_PASSWORD, admin_password=ADMIN_PASSWORD
    )
    assert await snapshot() == first


# Проверяет отказ seed для production до любых вставок.
async def test_seed_refuses_production_before_writing(db):
    with pytest.raises(ValueError):
        await seed_demo(db, environment="production")
    assert (await counts(db))["groups"] == 0


# Проверяет ограничения dev-команд по адресу, имени БД и окружению.
@pytest.mark.parametrize(
    "url,environment",
    [
        ("postgresql+asyncpg://localhost/production", "development"),
        ("postgresql+asyncpg://remote.example/mvp_dev", "development"),
        ("postgresql+asyncpg://localhost/mvp_dev", "production"),
    ],
)
def test_dev_command_guards(url, environment):
    with pytest.raises(ValueError):
        require_local_dev(url, environment)


# Проверяет запрет неизвестного статуса Task на уровне PostgreSQL.
async def test_task_status_is_enforced_by_postgresql(db, seeded):
    async with db.system_session() as session:
        session.add(Task(type="run", status="running", group_id=seeded["group_a"]))
        with pytest.raises(IntegrityError):
            await session.commit()
        await session.rollback()


# Проверяет согласованные FK и отсутствие лишних прямых связей предметной модели.
def test_exact_domain_relationships_and_no_direct_store_salesman_or_product_link():
    assert "store_id" not in Product.__table__.c
    assert "stores" not in Salesman.__mapper__.relationships
    assert Product.store_selector.property.mapper.class_ is StoreSelector
    assert Salesman.store_selector.property.mapper.class_ is StoreSelector
    assert Sale.product.property.mapper.class_ is Product
    assert Sale.import_source.property.mapper.class_ is ImportSource
