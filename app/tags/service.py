# Управляет общим справочником тегов и их назначением доступным предметным объектам.
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.auth.permissions import require_admin
from app.db.access import insert_tag_names, session_context
from app.db.errors import NotFound
from app.db.models import Product, Sale, Salesman, Store, Tag
from app.db.queries import commit, text_filter
from app.validate.tags import TagCreate, TagPage, TagRead

_MODELS = {"stores": Store, "products": Product, "sales": Sale, "salesmen": Salesman}


# Возвращает страницу общего справочника тегов с фильтрами.
async def list_tags(
    session: AsyncSession, *, page_number: int, page_size: int, filter_ids=None, filter_names=None
):
    filters = []
    if filter_ids is not None:
        filters.append(Tag.id.in_(filter_ids))
    if filter_names is not None:
        filters.append(text_filter(Tag.name, filter_names))
    total = await session.scalar(select(func.count()).select_from(Tag).where(*filters))
    rows = (
        await session.scalars(
            select(Tag)
            .where(*filters)
            .order_by(Tag.id)
            .offset((page_number - 1) * page_size)
            .limit(page_size)
        )
    ).all()
    return TagPage(
        items=[TagRead.model_validate(row) for row in rows],
        page_number=page_number,
        page_size=page_size,
        total=total,
    )


# Создаёт тег в общем справочнике после проверки административных прав.
async def create_tag(session: AsyncSession, data: TagCreate):
    context = session_context(session)
    if context is not None:
        require_admin(context)
    item = Tag(name=data.name)
    session.add(item)
    await commit(session)
    return item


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


# Полностью заменяет теги доступной записи одной транзакцией.
async def replace_tags(session: AsyncSession, resource: str, id: int, names: list[str]):
    item = await _get_tag_target(session, resource, id, for_update=True)
    tags = await _resolve_tags(session, item, names)
    item.tags = tags
    await commit(session)
    return tags


# Назначает тег по имени без дублирования связи.
async def add_tag(session: AsyncSession, resource: str, id: int, name: str):
    item = await _get_tag_target(session, resource, id, for_update=True)
    (tag,) = await _resolve_tags(session, item, [name])
    if tag not in item.tags:
        item.tags.append(tag)
    await commit(session)
    return sorted(item.tags, key=lambda tag: tag.id)
