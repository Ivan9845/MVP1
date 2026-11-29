# Выполняет SQL-запросы и сценарии создания и изменения магазинов и их подборок.
"""Explicit store and selector operations, without HTTP or access filtering."""

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.access import store_links_by_id, write_store_links
from app.db.models import Group, RulesList, Store, StoreSelector
from app.db.queries import commit, require, text_filter
from app.logic.errors import NotFound
from app.validate.stores import (
    SelectorCreate,
    SelectorPage,
    SelectorRead,
    SelectorUpdate,
    StoreCreate,
    StorePage,
    StoreUpdate,
    StoreWithRulesRead,
)


# Проверяет, что указанная группа существует.
async def _require_group(session: AsyncSession, group_id: int) -> None:
    group = await session.scalar(select(Group.id).where(Group.id == group_id))
    if group is None:
        raise NotFound("Group not found")


# Возвращает страницу доступных магазинов с фильтрами и общим количеством.
async def list_stores(
    session: AsyncSession,
    *,
    page_number: int,
    page_size: int,
    filter_ids: list[int] | None = None,
    filter_addresses: list[str] | None = None,
) -> StorePage:
    filters = []
    if filter_ids is not None:
        filters.append(Store.id.in_(filter_ids))
    if filter_addresses is not None:
        filters.append(text_filter(Store.address, filter_addresses))
    total = await session.scalar(select(func.count()).select_from(Store).where(*filters))
    stores = (
        await session.scalars(
            select(Store)
            .where(*filters)
            .order_by(Store.id)
            .offset((page_number - 1) * page_size)
            .limit(page_size)
        )
    ).all()
    return StorePage(
        items=[StoreWithRulesRead.model_validate(store) for store in stores],
        page_number=page_number,
        page_size=page_size,
        total=total,
    )


# Находит доступный магазин по ID или сообщает об отсутствии.
async def get_store(session: AsyncSession, store_id: int) -> StoreWithRulesRead:
    store = await session.scalar(
        select(Store).where(Store.id == store_id).execution_options(populate_existing=True)
    )
    if store is None:
        raise NotFound("Store not found")
    return StoreWithRulesRead.model_validate(store)


# Проверяет группу, создаёт магазин и сохраняет его в БД.
async def create_store(session: AsyncSession, data: StoreCreate) -> StoreWithRulesRead:
    await _require_group(session, data.group_id)
    store = Store(address=data.address, group_id=data.group_id, rules_list_id=data.rules_list_id)
    session.add(store)
    await commit(session)
    return await get_store(session, store.id)


# Изменяет адрес, группу и назначенный список правил доступного магазина.
async def update_store(session: AsyncSession, store_id: int, data: StoreUpdate) -> StoreWithRulesRead:
    if data.rules_list_id is not None:
        await require(session, RulesList, data.rules_list_id, for_update=True)
    store = await require(session, Store, store_id, for_update=True)
    await _require_group(session, data.group_id)
    store.address = data.address
    store.group_id = data.group_id
    if "rules_list_id" in data.model_fields_set:
        store.rules_list_id = data.rules_list_id
    await commit(session)
    return await get_store(session, store.id)


# Возвращает страницу подборок магазинов с фильтрами и общим количеством.
async def list_selectors(
    session: AsyncSession,
    *,
    page_number: int,
    page_size: int,
    filter_ids: list[int] | None = None,
    filter_names: list[str] | None = None,
) -> SelectorPage:
    filters = []
    if filter_ids is not None:
        filters.append(StoreSelector.id.in_(filter_ids))
    if filter_names is not None:
        filters.append(text_filter(StoreSelector.name, filter_names))
    total = await session.scalar(select(func.count()).select_from(StoreSelector).where(*filters))
    selectors = (
        await session.scalars(
            select(StoreSelector)
            .where(*filters)
            .order_by(StoreSelector.id)
            .offset((page_number - 1) * page_size)
            .limit(page_size)
        )
    ).all()
    links = await store_links_by_id(session, StoreSelector.stores, [item.id for item in selectors])
    return SelectorPage(
        items=[SelectorRead.from_selector(selector, links[selector.id]) for selector in selectors],
        page_number=page_number,
        page_size=page_size,
        total=total,
    )


# Возвращает доступную подборку с ID связанных магазинов.
async def get_selector(session: AsyncSession, selector_id: int) -> SelectorRead:
    selector = await require(session, StoreSelector, selector_id)
    links = await store_links_by_id(session, StoreSelector.stores, [selector_id])
    return SelectorRead.from_selector(selector, links[selector_id])


# Создаёт подборку со связями на магазины по ID.
async def create_selector(session: AsyncSession, data: SelectorCreate) -> SelectorRead:
    await _require_group(session, data.group_id)
    selector = StoreSelector(name=data.name, group_id=data.group_id)
    session.add(selector)
    ids = await write_store_links(session, selector, data.stores)
    await commit(session)
    return SelectorRead.from_selector(selector, ids)


# Изменяет подборку и полностью заменяет список её магазинов.
async def update_selector(
    session: AsyncSession, selector_id: int, data: SelectorUpdate
) -> SelectorRead:
    selector = await require(session, StoreSelector, selector_id, for_update=True)
    await _require_group(session, data.group_id)
    selector.name = data.name
    selector.group_id = data.group_id
    ids = await write_store_links(session, selector, data.stores)
    await commit(session)
    return SelectorRead.from_selector(selector, ids)
