# Читает и обновляет теги доступных предметных объектов.
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.db.access import delete_unused_tags, insert_tag_names, lock_tag_catalog
from app.db.errors import Conflict, NotFound
from app.db.models import Product, Sale, Salesman, Store, Tag

_MODELS = {"stores": Store, "products": Product, "sales": Sale, "salesmen": Salesman}


# Загружает доступную запись с тегами и блокирует её перед изменением связей.
async def _get_tag_target(session: AsyncSession, resource: str, id: int, *, for_update=False):
    model = _MODELS[resource]
    statement = (
        select(model)
        .where(model.id == id)
        .options(selectinload(model.tags))
        .execution_options(populate_existing=True)
    )
    if for_update:
        statement = statement.with_for_update()
    item = await session.scalar(statement)
    if item is None:
        raise NotFound(f"{model.__name__} not found")
    return item


# Находит теги по именам и создаёт недостающие для текущего назначения.
async def _resolve_tags(session: AsyncSession, item, names: list[str]) -> list[Tag]:
    requested = set(names)
    if not requested:
        return []
    tags = list(await session.scalars(select(Tag).where(Tag.name.in_(requested))))
    missing = requested - {tag.name for tag in tags}
    if missing:
        await insert_tag_names(session, item, missing)
        tags.extend(await session.scalars(select(Tag).where(Tag.name.in_(missing))))
    return sorted(tags, key=lambda tag: tag.id)


# Возвращает теги доступной пользователю предметной записи.
async def get_tags(session: AsyncSession, resource: str, id: int):
    item = await _get_tag_target(session, resource, id)
    return sorted(item.tags, key=lambda tag: tag.id)


# Заменяет теги доступной записи и удаляет неиспользуемые теги одной транзакцией.
async def replace_tags(session: AsyncSession, resource: str, id: int, names: list[str]):
    item = await _get_tag_target(session, resource, id, for_update=True)
    try:
        await lock_tag_catalog(session)
        tags = await _resolve_tags(session, item, names)
        item.tags = tags
        await session.flush()
        await delete_unused_tags(session)
        await session.commit()
    except IntegrityError as exc:
        await session.rollback()
        raise Conflict("The operation conflicts with an existing record or relationship") from exc
    return tags
