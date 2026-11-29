# Реализует операции с продажами, их фильтрами и связями с магазинами.
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.permissions import require_admin
from app.db.access import link_exists, session_context, store_links_by_id, write_store_links
from app.db.errors import InvalidInput
from app.db.models import Group, ImportSource, Product, Sale, Store
from app.db.queries import commit, require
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
        filters.append(link_exists(Sale.stores, filter_store_ids))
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
            .order_by(Sale.id)
            .offset((page_number - 1) * page_size)
            .limit(page_size)
        )
    ).all()
    links = await store_links_by_id(session, Sale.stores, [row.id for row in rows])
    return SalePage(
        items=[SaleRead.from_sale(row, links[row.id]) for row in rows],
        page_number=page_number,
        page_size=page_size,
        total=total,
    )


# Возвращает доступную продажу с ID связанных магазинов.
async def get_sale(session: AsyncSession, id: int) -> SaleRead:
    item = await require(session, Sale, id)
    links = await store_links_by_id(session, Sale.stores, [id])
    return SaleRead.from_sale(item, links[id])


# Создаёт продажу после проверки товара, источника и магазинов.
async def create_sale(session: AsyncSession, data: SaleCreate):
    await require(session, Group, data.group_id)
    await require(session, Product, data.product_id)
    if data.import_source_id is not None:
        context = session_context(session)
        if context is not None:
            require_admin(context)
        await require(session, ImportSource, data.import_source_id)
    item = Sale(**data.model_dump(exclude={"stores"}))
    session.add(item)
    ids = await write_store_links(session, item, data.stores)
    await commit(session)
    return SaleRead.from_sale(item, ids)


# Изменяет продажу и полностью заменяет её связи с магазинами.
async def update_sale(session: AsyncSession, id: int, data: SaleUpdate):
    item = await require(session, Sale, id, for_update=True)
    await require(session, Group, data.group_id)
    await require(session, Product, data.product_id)
    if data.import_source_id is not None and data.import_source_id != item.import_source_id:
        context = session_context(session)
        if context is not None:
            require_admin(context)
        await require(session, ImportSource, data.import_source_id)
    item.dt = data.dt
    item.group_id = data.group_id
    item.product_id = data.product_id
    item.import_source_id = data.import_source_id
    ids = await write_store_links(session, item, data.stores)
    await commit(session)
    return SaleRead.from_sale(item, ids)


# Возвращает доступные магазины для уже проверенной продажи.
async def _visible_stores(session: AsyncSession, id: int):
    statement = select(Store).where(link_exists(Store.sales, [id])).order_by(Store.id)
    return list(await session.scalars(statement))


# Возвращает данные магазинов, связанных с доступной продажей.
async def get_stores(session: AsyncSession, id: int):
    await require(session, Sale, id)
    return await _visible_stores(session, id)


# Полностью заменяет магазины продажи одной транзакцией.
async def replace_stores(session: AsyncSession, id: int, ids: list[int]):
    item = await require(session, Sale, id, for_update=True)
    await write_store_links(session, item, ids)
    stores = await _visible_stores(session, id)
    await commit(session)
    return stores


# Добавляет связь продажи с магазином по ID без дублирования.
async def add_store(session: AsyncSession, id: int, store_id: int):
    item = await require(session, Sale, id, for_update=True)
    await write_store_links(session, item, [store_id], replace=False)
    stores = await _visible_stores(session, id)
    await commit(session)
    return stores
