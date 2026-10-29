# Реализует получение, создание и изменение продавцов с проверкой связанных записей.
"""Explicit salesmen operations."""

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import Group, Salesman, StoreSelector
from app.db.queries import commit, require, text_filter
from app.validate.salesmen import SalesmanCreate, SalesmanPage, SalesmanRead, SalesmanUpdate


# Возвращает страницу доступных продавцов с фильтрами и общим количеством.
async def list_salesmen(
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
        filters.append(Salesman.id.in_(filter_ids))
    if filter_names is not None:
        filters.append(text_filter(Salesman.name, filter_names))
    if filter_selector_ids is not None:
        filters.append(Salesman.store_selector_id.in_(filter_selector_ids))
    if filter_group_ids is not None:
        filters.append(Salesman.group_id.in_(filter_group_ids))
    total = await session.scalar(select(func.count()).select_from(Salesman).where(*filters))
    rows = (
        await session.scalars(
            select(Salesman)
            .where(*filters)
            .order_by(Salesman.id)
            .offset((page_number - 1) * page_size)
            .limit(page_size)
        )
    ).all()
    return SalesmanPage(
        items=[SalesmanRead.model_validate(row) for row in rows],
        page_number=page_number,
        page_size=page_size,
        total=total,
    )


# Находит доступного продавца по ID или сообщает об отсутствии.
async def get_salesman(session: AsyncSession, id: int):
    return await require(session, Salesman, id)


# Проверяет группу и подборку, создаёт продавца и сохраняет его в БД.
async def create_salesman(session: AsyncSession, data: SalesmanCreate):
    await require(session, Group, data.group_id)
    if data.store_selector_id is not None:
        await require(session, StoreSelector, data.store_selector_id)
    item = Salesman(**data.model_dump())
    session.add(item)
    await commit(session)
    return item


# Изменяет данные продавца после проверки связанных записей.
async def update_salesman(session: AsyncSession, id: int, data: SalesmanUpdate):
    item = await require(session, Salesman, id)
    await require(session, Group, data.group_id)
    if data.store_selector_id is not None:
        await require(session, StoreSelector, data.store_selector_id)
    item.name = data.name
    item.group_id = data.group_id
    item.store_selector_id = data.store_selector_id
    await commit(session)
    return item
