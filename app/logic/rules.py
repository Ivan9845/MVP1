# Читает и изменяет правила магазина как единый агрегат списков и строк правил.
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.db.access import require_full_collection
from app.db.errors import InvalidInput, NotFound
from app.db.models import Rule, RulesList, Store
from app.db.queries import commit, require
from app.validate.rules import RulesListCreate, RulesListRead, RulesRead, RulesReplace


# Загружает списки правил магазина вместе с правилами в стабильном порядке.
async def _lists(session: AsyncSession, store_id: int):
    return list(
        (
            await session.scalars(
                select(RulesList)
                .where(RulesList.store_id == store_id)
                .options(selectinload(RulesList.rules))
                .order_by(RulesList.id)
            )
        ).all()
    )


# Возвращает весь агрегат правил доступного магазина.
async def get_rules(session: AsyncSession, store_id: int):
    await require(session, Store, store_id)
    return RulesRead(
        lists=[RulesListRead.from_list(item) for item in await _lists(session, store_id)]
    )


# Создаёт для магазина один новый список правил в его группе.
async def add_rules(session: AsyncSession, store_id: int, data: RulesListCreate):
    store = await require(session, Store, store_id)
    item = RulesList(
        store_id=store.id, group_id=store.group_id, rules=[Rule(rule=value) for value in data.rules]
    )
    session.add(item)
    await commit(session)
    return RulesListRead.from_list(item)


# Атомарно заменяет списки и правила магазина, проверяя все переданные ID.
async def replace_rules(session: AsyncSession, store_id: int, data: RulesReplace):
    store = await require(session, Store, store_id, for_update=True)
    await require_full_collection(session, store, "rules_lists")
    current = {item.id: item for item in await _lists(session, store_id)}
    ids = [item.id for item in data.lists if item.id is not None]
    if len(ids) != len(set(ids)):
        raise InvalidInput("Rule list IDs must not repeat")
    if any(id not in current for id in ids):
        raise NotFound("Rule list does not belong to this store")
    for id, item in current.items():
        if id not in ids:
            await session.delete(item)
    for item_data in data.lists:
        if item_data.id is None:
            item = RulesList(store_id=store.id, group_id=store.group_id)
            session.add(item)
        else:
            item = current[item_data.id]
            item.group_id = store.group_id
        item.rules = [Rule(rule=value) for value in item_data.rules]
    await commit(session)
    return await get_rules(session, store_id)
