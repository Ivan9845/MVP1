# Реализует операции с продажами, их фильтрами и связями с магазинами.
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.auth.permissions import require_admin
from app.db.access import require_full_collection, scoped_any, session_context
from app.db.errors import InvalidInput
from app.db.models import Group, ImportSource, Product, Sale, Store
from app.db.queries import commit, load_ids, require
from app.validate.sales import SaleCreate, SalePage, SaleRead, SaleUpdate


# Возвращает страницу доступных продаж с фильтрами, датами и общим количеством.
async def list_sales(
    session: AsyncSession,
    *,
    page_number: int,
    page_size: int,
    filter_ids=None,
    filter_product_ids=None,
    filter_import_source_ids=None,
    filter_store_ids=None,
    filter_dts=None,
    dt_from=None,
    dt_to=None,
    filter_group_ids=None,
):
    if dt_from is not None and dt_to is not None and dt_from > dt_to:
        raise InvalidInput("dt_from must not be later than dt_to")
    filters = []
    for column, ids in (
        (Sale.id, filter_ids),
        (Sale.product_id, filter_product_ids),
        (Sale.import_source_id, filter_import_source_ids),
        (Sale.group_id, filter_group_ids),
    ):
        if ids is not None:
            filters.append(column.in_(ids))
    if filter_store_ids is not None:
        filters.append(scoped_any(session, Sale.stores, Store.id.in_(filter_store_ids)))
    if filter_dts is not None:
        filters.append(Sale.dt.in_(filter_dts))
    if dt_from is not None:
        filters.append(Sale.dt >= dt_from)
    if dt_to is not None:
        filters.append(Sale.dt <= dt_to)
    total = await session.scalar(select(func.count()).select_from(Sale).where(*filters))
    rows = (
        await session.scalars(
            select(Sale)
            .where(*filters)
            .options(selectinload(Sale.stores))
            .order_by(Sale.id)
            .offset((page_number - 1) * page_size)
            .limit(page_size)
        )
    ).all()
    return SalePage(
        items=[SaleRead.from_sale(row) for row in rows],
        page_number=page_number,
        page_size=page_size,
        total=total,
    )


# Находит доступную продажу с магазинами и при необходимости блокирует запись.
async def get_sale(session: AsyncSession, id: int, *, for_update=False):
    statement = (
        select(Sale)
        .where(Sale.id == id)
        .options(selectinload(Sale.stores))
        .execution_options(populate_existing=True)
    )
    if for_update:
        statement = statement.with_for_update()
    item = await session.scalar(statement)
    if item is None:
        from app.db.errors import NotFound

        raise NotFound("Sale not found")
    return item


# Создаёт продажу после проверки товара, источника и магазинов.
async def create_sale(session: AsyncSession, data: SaleCreate):
    await require(session, Group, data.group_id)
    await require(session, Product, data.product_id)
    if data.import_source_id is not None:
        context = session_context(session)
        if context is not None:
            require_admin(context)
        await require(session, ImportSource, data.import_source_id)
    stores = await load_ids(session, Store, data.stores)
    item = Sale(**data.model_dump(exclude={"stores"}), stores=stores)
    session.add(item)
    await commit(session)
    return item


# Изменяет продажу и полностью заменяет её связи с магазинами.
async def update_sale(session: AsyncSession, id: int, data: SaleUpdate):
    item = await get_sale(session, id, for_update=True)
    await require_full_collection(session, item, "stores")
    await require(session, Group, data.group_id)
    await require(session, Product, data.product_id)
    if data.import_source_id is not None and data.import_source_id != item.import_source_id:
        context = session_context(session)
        if context is not None:
            require_admin(context)
        await require(session, ImportSource, data.import_source_id)
    stores = await load_ids(session, Store, data.stores)
    item.dt = data.dt
    item.group_id = data.group_id
    item.product_id = data.product_id
    item.import_source_id = data.import_source_id
    item.stores = stores
    await commit(session)
    return item


# Возвращает магазины, связанные с доступной продажей.
async def get_stores(session: AsyncSession, id: int):
    return (await get_sale(session, id)).stores


# Полностью заменяет магазины продажи одной транзакцией.
async def replace_stores(session: AsyncSession, id: int, ids: list[int]):
    item = await get_sale(session, id, for_update=True)
    await require_full_collection(session, item, "stores")
    stores = await load_ids(session, Store, ids)
    item.stores = stores
    await commit(session)
    return stores


# Добавляет доступный магазин к продаже без дублирования связи.
async def add_store(session: AsyncSession, id: int, store_id: int):
    item = await get_sale(session, id, for_update=True)
    store = await require(session, Store, store_id)
    if all(existing.id != store.id for existing in item.stores):
        item.stores.append(store)
    await commit(session)
    return await get_stores(session, id)
