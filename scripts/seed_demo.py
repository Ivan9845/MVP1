# Заполняет локальную БД воспроизводимыми demo-данными и профилями доступа.
"""One reproducible demo dataset per database; never deletes existing records."""

import argparse
import asyncio
import random
from datetime import UTC, datetime, timedelta

from faker import Faker
from sqlalchemy import select, text

from app.auth.security import hash_password
from app.core.config import Settings
from app.core.db import Database
from app.db.models import (
    Achievement,
    DemoSeedRun,
    Group,
    ImportSource,
    Product,
    Rule,
    RulesList,
    Sale,
    Salesman,
    Store,
    StoreSelector,
    Tag,
    Task,
    User,
)
from scripts.create_schema import require_local_dev

COUNTS = {
    "groups": 6,
    "users": 20,
    "stores": 43,
    "store_selectors": 15,
    "products": 103,
    "import_sources": 15,
    "sales": 503,
    "salesmen": 33,
    "rules_lists": 33,
    "rules": 103,
    "achievements": 83,
    "tags": 26,
    "tasks": 103,
}


# Создаёт базовый demo-набор один раз под транзакционной блокировкой.
async def _seed_base(database: Database, *, seed: int, environment: str, password: str) -> dict:
    require_local_dev(database.engine.url, environment)
    rng = random.Random(seed)
    fake = Faker("en_US")
    fake.seed_instance(seed)
    anchor = datetime(2026, 9, 1, 12, tzinfo=UTC)
    async with database.system_session() as session:
        # A transaction-scoped lock serializes concurrent seed invocations.
        await session.execute(text("SELECT pg_advisory_xact_lock(2874202642)"))
        existing = await session.get(DemoSeedRun, "stage2-demo-v1")
        if existing is not None:
            return {"created": False, "seed": existing.seed, "counts": COUNTS}
        groups = [
            Group(name=f"Demo {seed}: {name}")
            for name in ("North", "South", "East", "West", "Central", "Coastal")
        ]
        session.add_all(groups)
        await session.flush()
        users = [
            User(
                name=f"demo_{seed}_{fake.unique.user_name()}",
                hash=await hash_password(password),
                is_admin=False,
                groups=rng.sample(groups, rng.randint(1, 3)),
            )
            for i in range(15)
        ]
        stores = [
            Store(
                address=fake.unique.street_address(), group_id=groups[i % 6].id, tags=[], tasks=[]
            )
            for i in range(40)
        ]
        session.add_all(users + stores)
        await session.flush()
        selectors = []
        for i in range(12):
            group = groups[i % 6]
            candidates = [item for item in stores if item.group_id == group.id]
            selectors.append(
                StoreSelector(
                    name=f"Demo {seed}: {fake.city()} stores {i + 1}",
                    group_id=group.id,
                    stores=rng.sample(candidates, rng.randint(1, len(candidates))),
                )
            )
        session.add_all(selectors)
        await session.flush()
        products = []
        salesmen = []
        for i in range(100):
            group = groups[i % 6]
            selector = rng.choice([item for item in selectors if item.group_id == group.id])
            name = rng.choice(
                (
                    "Roasted coffee",
                    "Organic tea",
                    "Whole grain bread",
                    "Fresh apples",
                    "Mineral water",
                    "Farm cheese",
                    "Olive oil",
                    "Dark chocolate",
                )
            )
            products.append(
                Product(
                    name=f"{name} {i + 1}",
                    group_id=group.id,
                    store_selector_id=selector.id,
                    tags=[],
                    tasks=[],
                )
            )
        for i in range(30):
            group = groups[i % 6]
            selector = rng.choice([item for item in selectors if item.group_id == group.id])
            salesmen.append(
                Salesman(
                    name=fake.unique.name(),
                    group_id=group.id,
                    store_selector_id=selector.id,
                    tags=[],
                    tasks=[],
                )
            )
        sources = [
            ImportSource(
                dt=anchor + timedelta(days=i), filename=f"demo-{seed}-sales-{i + 1:02d}.csv"
            )
            for i in range(15)
        ]
        session.add_all(products + salesmen + sources)
        await session.flush()
        sales = []
        for i in range(500):
            product = rng.choice(products)
            source = sources[i % 15]
            candidates = [item for item in stores if item.group_id == product.group_id]
            sales.append(
                Sale(
                    dt=source.dt - timedelta(days=rng.randint(1, 30), hours=rng.randint(0, 23)),
                    group_id=product.group_id,
                    product_id=product.id,
                    import_source_id=source.id,
                    stores=rng.sample(candidates, rng.randint(1, 3)),
                    tags=[],
                    tasks=[],
                )
            )
        session.add_all(sales)
        await session.flush()
        lists = [
            RulesList(store_id=store.id, group_id=store.group_id, rules=[])
            for store in rng.sample(stores, 30)
        ]
        for i in range(100):
            lists[i % 30].rules.append(
                Rule(
                    rule=rng.choice(
                        (
                            "Check stock availability before opening",
                            "Verify shelf prices against the current catalog",
                            "Keep chilled products at the required temperature",
                            "Record damaged goods in the daily inventory log",
                            "Confirm the cash register balance at closing",
                        )
                    )
                )
            )
        session.add_all(lists)
        session.add_all(
            [
                Achievement(
                    salesman_id=salesmen[i % 30].id,
                    description=rng.choice(
                        (
                            "Exceeded the monthly sales target",
                            "Completed customer service training",
                            "Maintained accurate inventory for a full quarter",
                            "Received excellent customer feedback",
                        )
                    ),
                )
                for i in range(80)
            ]
        )
        names = (
            "Priority",
            "Seasonal",
            "Inventory",
            "Promotion",
            "New arrival",
            "Local supplier",
            "Fresh",
            "Organic",
            "Premium",
            "Budget",
            "Featured",
            "Online",
            "Retail",
            "Wholesale",
            "North",
            "South",
            "Weekend",
            "Holiday",
            "Review",
            "Approved",
            "Training",
            "Quality",
            "Customer favorite",
            "Limited stock",
            "Restock",
        )
        tags = [Tag(name=name) for name in names]
        session.add_all(tags)
        await session.flush()
        for entity in stores + products + sales + salesmen:
            entity.tags = rng.sample(tags, rng.randint(1, 4))
        resources = {"stores": stores, "products": products, "sales": sales, "salesmen": salesmen}
        for i in range(100):
            group = groups[i % 6]
            created = anchor + timedelta(days=20, hours=i)
            status = ("created", "failed", "successful")[i % 3]
            links = {key: [] for key in resources}
            selected = list(resources) if i == 0 else rng.sample(list(resources), rng.randint(1, 3))
            for key in selected:
                candidates = [item for item in resources[key] if item.group_id == group.id]
                links[key] = rng.sample(candidates, rng.randint(1, min(3, len(candidates))))
            session.add(
                Task(
                    type=rng.choice(("run", "recalculate", "validate")),
                    status=status,
                    group_id=group.id,
                    dt_create=created,
                    dt_lastupdate=created
                    if status == "created"
                    else created + timedelta(minutes=rng.randint(1, 60)),
                    **links,
                )
            )
        session.add(DemoSeedRun(name="stage2-demo-v1", seed=seed))
        await session.commit()
        return {"created": True, "seed": seed, "counts": COUNTS}


# Добавляет demo-профили и данные разных групп для ручной проверки доступа.
async def _seed_access_demo(database, seed, password, admin_password, admin_name):
    names = [admin_name, "user_a", "user_b", "user_ab", "user_empty"]
    if (
        not admin_name
        or len(admin_name) > 255
        or admin_name.casefold() in {"admin", "administrator", "root"}
        or len(set(names)) != 5
    ):
        raise ValueError("DEMO_ADMIN_NAME must be a unique personal login")
    async with database.system_session() as session:
        await session.execute(text("SELECT pg_advisory_xact_lock(2874202642)"))
        if await session.get(DemoSeedRun, "stage3-auth-v1") is not None:
            return False
        if await session.scalar(select(User.id).where(User.name.in_(names)).limit(1)) is not None:
            raise ValueError("A requested demo login already exists; refusing to overwrite users")
        groups = []
        for suffix in ("North", "South", "East"):
            matches = list(
                await session.scalars(select(Group).where(Group.name == f"Demo {seed}: {suffix}"))
            )
            if len(matches) != 1:
                raise ValueError(
                    "Demo groups are missing or ambiguous; existing data was not changed"
                )
            groups.append(matches[0])
        for name, memberships, admin in (
            (admin_name, [], True),
            ("user_a", groups[:1], False),
            ("user_b", groups[1:2], False),
            ("user_ab", groups[:2], False),
            ("user_empty", [], False),
        ):
            session.add(
                User(
                    name=name,
                    hash=await hash_password(admin_password if admin else password),
                    is_admin=admin,
                    groups=memberships,
                )
            )
        tag = Tag(name="Access demo")
        session.add(tag)
        for i, group in enumerate(groups):
            label = chr(65 + i)
            store = Store(address=f"Store {label}", group_id=group.id, tags=[tag], tasks=[])
            session.add(store)
            await session.flush()
            selector = StoreSelector(name=f"Selector {label}", group_id=group.id, stores=[store])
            session.add(selector)
            await session.flush()
            product = Product(
                name=f"Product {label}",
                group_id=group.id,
                store_selector_id=selector.id,
                tags=[tag],
                tasks=[],
            )
            salesman = Salesman(
                name=f"Salesman {label}",
                group_id=group.id,
                store_selector_id=selector.id,
                tags=[tag],
                tasks=[],
            )
            session.add_all(
                [
                    product,
                    salesman,
                    RulesList(
                        store_id=store.id,
                        group_id=group.id,
                        rules=[Rule(rule=f"Check store {label} inventory")],
                    ),
                ]
            )
            await session.flush()
            sale = Sale(
                dt=datetime(2026, 10, i + 1, tzinfo=UTC),
                group_id=group.id,
                product_id=product.id,
                stores=[store],
                tags=[tag],
                tasks=[],
            )
            session.add_all(
                [
                    sale,
                    Achievement(
                        salesman_id=salesman.id, description=f"Completed store {label} training"
                    ),
                ]
            )
            await session.flush()
            session.add(
                Task(
                    type="run",
                    status="created",
                    group_id=group.id,
                    stores=[store],
                    products=[product],
                    sales=[sale],
                    salesmen=[salesman],
                )
            )
        session.add(DemoSeedRun(name="stage3-auth-v1", seed=seed))
        await session.commit()
        return True


# Проверяет dev-настройки и создаёт недостающие части demo-набора без перезаписи данных.
async def seed_demo(
    database: Database,
    *,
    seed: int = 42,
    environment: str = "development",
    password: str | None = None,
    admin_password: str | None = None,
    admin_name: str | None = None,
):
    require_local_dev(database.engine.url, environment)
    settings = Settings()
    password = (
        password
        if password is not None
        else (settings.demo_password.get_secret_value() if settings.demo_password else None)
    )
    admin_password = (
        admin_password
        if admin_password is not None
        else (
            settings.demo_admin_password.get_secret_value()
            if settings.demo_admin_password
            else None
        )
    )
    admin_name = admin_name or settings.demo_admin_name
    if not password or not admin_password or min(len(password), len(admin_password)) < 12:
        raise ValueError(
            "Set private DEMO_PASSWORD and DEMO_ADMIN_PASSWORD (at least 12 characters)"
        )
    base = await _seed_base(database, seed=seed, environment=environment, password=password)
    upgraded = await _seed_access_demo(database, base["seed"], password, admin_password, admin_name)
    return {
        "created": base["created"] or upgraded,
        "seed": base["seed"],
        "counts": COUNTS,
        "admin_login": admin_name,
    }


# Открывает БД для seed, запускает заполнение и освобождает подключение.
async def _run(settings: Settings, seed: int) -> dict:
    require_local_dev(settings.database_url, settings.environment)
    database = Database(settings.database_url, schema=settings.database_schema)
    try:
        return await seed_demo(database, seed=seed, environment=settings.environment)
    finally:
        await database.dispose()


# Читает seed из CLI и запускает заполнение локальной demo-БД.
def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--seed", type=int, default=42)
    arguments = parser.parse_args()
    result = asyncio.run(_run(Settings(), arguments.seed))
    print(result)


if __name__ == "__main__":
    main()
