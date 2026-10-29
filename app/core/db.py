# Создаёт подключение к PostgreSQL и обычные либо явно системные сессии SQLAlchemy.
"""Async connection factory; application startup does not create database tables."""

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from app.db.access import _SYSTEM_TOKEN, ScopedSession


class Database:
    # Создаёт async engine и фабрику сессий с необязательной PostgreSQL-схемой.
    def __init__(self, database_url: str, *, schema: str | None = None) -> None:
        connect_args = (
            {"server_settings": {"search_path": '"' + schema.replace('"', '""') + '"'}}
            if schema is not None
            else {}
        )
        self.engine = create_async_engine(
            database_url, pool_pre_ping=True, connect_args=connect_args
        )
        if schema is not None:
            self.engine = self.engine.execution_options(schema_translate_map={None: schema})
        self.session_factory = async_sessionmaker(
            self.engine,
            expire_on_commit=False,
            sync_session_class=ScopedSession,
        )

    # Создаёт обычную сессию с неизменяемым контекстом прав пользователя.
    def session(self, context=None) -> AsyncSession:
        return self.session_factory(info={"access_context": context})

    # Явно создаёт доверенную системную сессию без пользовательского ORM-фильтра.
    def system_session(self) -> AsyncSession:
        return self.session_factory(info={"_system_token": _SYSTEM_TOKEN})

    # Закрывает пул подключений PostgreSQL при завершении процесса.
    async def dispose(self) -> None:
        await self.engine.dispose()
