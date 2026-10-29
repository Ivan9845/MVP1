# Содержит общие проверки записей, сохранение транзакции и построение текстовых фильтров.
"""Small repeated SQL operations; no repository or CRUD abstraction."""

from sqlalchemy import or_, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.errors import Conflict, NotFound


# Находит доступную запись по ID и при необходимости блокирует её для изменения.
async def require(session: AsyncSession, model, id: int, *, for_update=False):
    statement = select(model).where(model.id == id)
    if for_update:
        statement = statement.with_for_update()
    item = await session.scalar(statement)
    if item is None:
        raise NotFound(f"{model.__name__} not found")
    return item


# Проверяет все указанные ID и возвращает соответствующие доступные записи.
async def load_ids(session: AsyncSession, model, ids: list[int]):
    ids = sorted(set(ids))
    if not ids:
        return []
    values = list(
        (await session.scalars(select(model).where(model.id.in_(ids)).order_by(model.id))).all()
    )
    if len(values) != len(ids):
        raise NotFound(f"One or more {model.__name__} records not found")
    return values


# Сохраняет транзакцию, превращая конфликт целостности в прикладную ошибку.
async def commit(session: AsyncSession) -> None:
    try:
        await session.commit()
    except IntegrityError as exc:
        await session.rollback()
        raise Conflict("The operation conflicts with an existing record or relationship") from exc


# Строит поиск по подстрокам без учёта регистра и экранирует специальные символы.
def text_filter(column, values: list[str]):
    patterns = [
        "%" + value.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_") + "%"
        for value in values
    ]
    return or_(*(column.ilike(pattern, escape="\\") for pattern in patterns))
