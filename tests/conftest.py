# Готовит изолированные PostgreSQL-схемы, пользователей, данные и HTTP-клиенты тестов.
import os
import uuid

import httpx
import pytest
from broker_stub import RecordingBroker
from sqlalchemy import text
from sqlalchemy.engine import make_url

os.environ.setdefault("JWT_SECRET", "stage3-test-signing-secret-never-used-in-real-environments")

from app.auth.security import hash_password, issue_token
from app.core.config import Settings
from app.core.db import Database
from app.db.models import Base, Group, Store, StoreSelector, User
from app.main import create_app


# Проверяет наличие и безопасное имя отдельной test PostgreSQL перед запуском тестов.
def pytest_sessionstart(session):
    url = os.getenv("TEST_DATABASE_URL")
    if not url:
        raise pytest.UsageError(
            "Set TEST_DATABASE_URL to a separate PostgreSQL database ending in _test; "
            "for example postgresql+asyncpg://mvp:password@localhost:5432/mvp_test"
        )
    try:
        parsed = make_url(url)
    except Exception as error:
        raise pytest.UsageError("TEST_DATABASE_URL must be a valid PostgreSQL URL") from error
    if parsed.drivername != "postgresql+asyncpg" or not (parsed.database or "").endswith("_test"):
        raise pytest.UsageError(
            "TEST_DATABASE_URL must use postgresql+asyncpg and a database ending in _test"
        )


# Создаёт уникальную PostgreSQL-схему теста и удаляет только её после завершения.
@pytest.fixture
async def db():
    database = Database(os.environ["TEST_DATABASE_URL"])
    schema = "test_" + uuid.uuid4().hex
    try:
        async with database.engine.begin() as connection:
            await connection.execute(text(f'CREATE SCHEMA "{schema}"'))
        database.engine = database.engine.execution_options(schema_translate_map={None: schema})
        database.session_factory.configure(bind=database.engine)
        async with database.engine.begin() as connection:
            await connection.run_sync(Base.metadata.create_all)
        yield database
    finally:
        async with database.engine.begin() as connection:
            await connection.execute(text(f'DROP SCHEMA IF EXISTS "{schema}" CASCADE'))
        await database.dispose()


# Создаёт базовые группы, магазины и подборки для независимого теста.
@pytest.fixture
async def seeded(db):
    async with db.system_session() as session:
        group_a, group_b = Group(name="Group A"), Group(name="Group B")
        session.add_all([group_a, group_b])
        await session.flush()
        stores = [
            Store(address="Central", group_id=group_a.id),
            Store(address="North", group_id=group_b.id),
            Store(address="Eastern Central", group_id=group_b.id),
            Store(address="Southern Central", group_id=group_a.id),
        ]
        session.add_all(stores)
        await session.flush()
        selectors = [
            StoreSelector(name="Daily", group_id=group_a.id, stores=stores[:2]),
            StoreSelector(name="Backup", group_id=group_b.id, stores=stores[2:3]),
            StoreSelector(name="Daily reserve", group_id=group_b.id, stores=[]),
            StoreSelector(name="Daily extended", group_id=group_a.id, stores=[]),
        ]
        session.add_all(selectors)
        await session.commit()
        return {
            "group_a": group_a.id,
            "group_b": group_b.id,
            "stores": [store.id for store in stores],
            "selectors": [selector.id for selector in selectors],
        }


# Создаёт тестовое FastAPI-приложение с временными файлами и записывающим брокером.
@pytest.fixture
def app(db, tmp_path):
    settings = Settings(
        database_url=os.environ["TEST_DATABASE_URL"],
        upload_dir=tmp_path / "uploads",
        environment="test",
        _env_file=None,
    )
    return create_app(settings, database=db, broker=RecordingBroker())


# Создаёт личного тестового администратора для защищённых API-запросов.
@pytest.fixture
async def test_admin(db):
    async with db.system_session() as session:
        user = User(
            name="test.operator",
            hash=await hash_password("test-only-password-long"),
            is_admin=True,
            groups=[],
        )
        session.add(user)
        await session.commit()
        return user.id


# Открывает HTTP-клиент с Bearer-токеном тестового администратора.
@pytest.fixture
async def client(app, test_admin):
    token = issue_token(test_admin, app.state.settings.jwt_secret.get_secret_value())
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app),
        base_url="http://test",
        headers={"Authorization": "Bearer " + token},
    ) as client:
        yield client


# Открывает HTTP-клиент без авторизации для явной проверки токенов и отказов.
@pytest.fixture
async def raw_client(app):
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as client:
        yield client


# Создаёт пользователей разных групп, admin и пользователя без групп для тестов доступа.
@pytest.fixture
async def auth_users(db):
    async with db.system_session() as session:
        groups = [Group(name="Security A"), Group(name="Security B"), Group(name="Security C")]
        session.add_all(groups)
        await session.flush()
        users = {}
        password_hash = await hash_password("security-test-password")
        for name, memberships in (
            ("user_a", [groups[0]]),
            ("user_b", [groups[1]]),
            ("user_ab", groups[:2]),
            ("user_empty", []),
            ("operator.personal", []),
        ):
            user = User(
                name=name,
                hash=password_hash,
                is_admin=name == "operator.personal",
                groups=memberships,
            )
            session.add(user)
            users[name] = user
        await session.commit()
        return {
            "groups": [group.id for group in groups],
            "users": {name: user.id for name, user in users.items()},
        }


# Готовит фабрику Bearer-заголовков для разных тестовых пользователей.
@pytest.fixture
def auth_headers(app, auth_users):
    # Формирует Bearer-заголовок выбранного пользователя тестовой БД.
    def headers(name="user_a"):
        return {
            "Authorization": "Bearer "
            + issue_token(
                auth_users["users"][name], app.state.settings.jwt_secret.get_secret_value()
            )
        }

    return headers
