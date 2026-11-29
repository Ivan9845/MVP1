# Выполняет SQL-запросы и сценарии создания и изменения магазинов и их подборок.
"""Explicit store and selector operations, without HTTP or access filtering."""

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import joinedload, selectinload

from app.db.access import require_full_collection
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


# Возвращает все доступные магазины по ID и отклоняет неполный набор.
async def _find_stores(session: AsyncSession, store_ids: list[int]) -> list[Store]:
    unique_ids = sorted(set(store_ids))
    if not unique_ids:
        return []
    stores = list(
        (
            await session.scalars(select(Store).where(Store.id.in_(unique_ids)).order_by(Store.id))
        ).all()
    )
    if len(stores) != len(unique_ids):
        raise NotFound("One or more stores not found")
    return stores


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
            .options(joinedload(Store.rules_list))
            .order_by(Store.id)
            .offset((page_number - 1) * page_size)
            .limit(page_size)
        )
    ).all()
    return StorePage(
        items=[StoreWithRulesRead.from_store(store) for store in stores],
        page_number=page_number,
        page_size=page_size,
        total=total,
    )


# Находит доступный магазин по ID или сообщает об отсутствии.
async def get_store(session: AsyncSession, store_id: int) -> StoreWithRulesRead:
    store = await session.scalar(
        select(Store)
        .where(Store.id == store_id)
        .options(joinedload(Store.rules_list))
        .execution_options(populate_existing=True)
    )
    if store is None:
        raise NotFound("Store not found")
    return StoreWithRulesRead.from_store(store)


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
            .options(selectinload(StoreSelector.stores))
            .order_by(StoreSelector.id)
            .offset((page_number - 1) * page_size)
            .limit(page_size)
        )
    ).all()
    return SelectorPage(
        items=[SelectorRead.from_selector(selector) for selector in selectors],
        page_number=page_number,
        page_size=page_size,
        total=total,
    )


# Находит подборку с магазинами и при необходимости блокирует её для изменения.
async def get_selector(
    session: AsyncSession, selector_id: int, *, for_update=False
) -> StoreSelector:
    statement = (
        select(StoreSelector)
        .where(StoreSelector.id == selector_id)
        .options(selectinload(StoreSelector.stores))
        .execution_options(populate_existing=True)
    )
    if for_update:
        statement = statement.with_for_update()
    selector = await session.scalar(statement)
    if selector is None:
        raise NotFound("Store selector not found")
    return selector


# Создаёт подборку и связывает её с указанными доступными магазинами.
async def create_selector(session: AsyncSession, data: SelectorCreate) -> StoreSelector:
    await _require_group(session, data.group_id)
    stores = await _find_stores(session, data.stores)
    selector = StoreSelector(name=data.name, group_id=data.group_id, stores=stores)
    session.add(selector)
    await commit(session)
    return selector


# Изменяет подборку и полностью заменяет список её магазинов.
async def update_selector(
    session: AsyncSession, selector_id: int, data: SelectorUpdate
) -> StoreSelector:
    selector = await get_selector(session, selector_id, for_update=True)
    await require_full_collection(session, selector, "stores")
    await _require_group(session, data.group_id)
    stores = await _find_stores(session, data.stores)
    selector.name = data.name
    selector.group_id = data.group_id
    selector.stores = stores
    await commit(session)
    return selector
