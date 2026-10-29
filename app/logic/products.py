# Реализует получение, создание и изменение товаров с проверкой связанных записей.
"""Explicit products operations."""

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import Group, Product, StoreSelector
from app.db.queries import commit, require, text_filter
from app.validate.products import ProductCreate, ProductPage, ProductRead, ProductUpdate


# Возвращает страницу доступных товаров с фильтрами и общим количеством.
async def list_products(
    session: AsyncSession,
    *,
    page_number: int,
    page_size: int,
    filter_ids=None,
    filter_names=None,
    filter_selector_ids=None,
    filter_group_ids=None,
):
    filters = []
    if filter_ids is not None:
        filters.append(Product.id.in_(filter_ids))
    if filter_names is not None:
        filters.append(text_filter(Product.name, filter_names))
    if filter_selector_ids is not None:
        filters.append(Product.store_selector_id.in_(filter_selector_ids))
    if filter_group_ids is not None:
        filters.append(Product.group_id.in_(filter_group_ids))
    total = await session.scalar(select(func.count()).select_from(Product).where(*filters))
    rows = (
        await session.scalars(
            select(Product)
            .where(*filters)
            .order_by(Product.id)
            .offset((page_number - 1) * page_size)
            .limit(page_size)
        )
    ).all()
    return ProductPage(
        items=[ProductRead.model_validate(row) for row in rows],
        page_number=page_number,
        page_size=page_size,
        total=total,
    )


# Находит доступный товар по ID или сообщает об отсутствии.
async def get_product(session: AsyncSession, id: int):
    return await require(session, Product, id)


# Проверяет связанные записи, создаёт товар и сохраняет его в БД.
async def create_product(session: AsyncSession, data: ProductCreate):
    await require(session, Group, data.group_id)
    if data.store_selector_id is not None:
        await require(session, StoreSelector, data.store_selector_id)
    item = Product(**data.model_dump())
    session.add(item)
    await commit(session)
    return item


# Изменяет данные товара после проверки его группы и связанной подборки.
async def update_product(session: AsyncSession, id: int, data: ProductUpdate):
    item = await require(session, Product, id)
    await require(session, Group, data.group_id)
    if data.store_selector_id is not None:
        await require(session, StoreSelector, data.store_selector_id)
    item.name = data.name
    item.group_id = data.group_id
    item.store_selector_id = data.store_selector_id
    await commit(session)
    return item
