# Управляет общим справочником тегов и их назначением доступным предметным объектам.
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.auth.permissions import require_admin
from app.db.access import scoped_any, session_context
from app.db.models import Product, Sale, Salesman, Store, Tag, associations
from app.db.queries import commit, load_ids, require, text_filter
from app.validate.tags import TagCreate, TagPage, TagRead

_LINKS = {
    Store: (associations.stores_tags, "store_id", "stores"),
    Product: (associations.products_tags, "product_id", "products"),
    Sale: (associations.sales_tags, "sale_id", "sales"),
    Salesman: (associations.salesmen_tags, "salesman_id", "salesmen"),
}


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


# Возвращает теги, используемые доступными записями выбранного типа.
async def available_tags(session: AsyncSession, resource: str):
    model = _MODELS[resource]
    _, _, relation = _LINKS[model]
    return list(
        (
            await session.scalars(
                select(Tag).where(scoped_any(session, getattr(Tag, relation))).order_by(Tag.id)
            )
        ).all()
    )


# Возвращает теги доступной пользователю предметной записи.
async def get_tags(session: AsyncSession, resource: str, id: int):
    model = _MODELS[resource]
    await require(session, model, id)
    item = await session.scalar(
        select(model)
        .where(model.id == id)
        .options(selectinload(model.tags))
        .execution_options(populate_existing=True)
    )
    return sorted(item.tags, key=lambda tag: tag.id)


# Полностью заменяет теги доступной записи одной транзакцией.
async def replace_tags(session: AsyncSession, resource: str, id: int, tag_ids: list[int]):
    model = _MODELS[resource]
    await require(session, model, id)
    tags = await load_ids(session, Tag, tag_ids)
    item = await session.scalar(
        select(model).where(model.id == id).options(selectinload(model.tags)).with_for_update()
    )
    item.tags = tags
    await commit(session)
    return tags


# Назначает существующий тег доступной записи без дублирования связи.
async def add_tag(session: AsyncSession, resource: str, id: int, tag_id: int):
    model = _MODELS[resource]
    await require(session, model, id)
    tag = await require(session, Tag, tag_id)
    item = await session.scalar(
        select(model).where(model.id == id).options(selectinload(model.tags)).with_for_update()
    )
    if all(existing.id != tag_id for existing in item.tags):
        item.tags.append(tag)
    await commit(session)
    return await get_tags(session, resource, id)
