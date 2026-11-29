# Управляет списками правил и отдельными правилами.
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.db.errors import NotFound
from app.db.models import Group, Rule, RulesList
from app.db.queries import commit, require
from app.validate.rules import RuleCreate, RulesListCreate


async def list_rules_lists(session: AsyncSession):
    return (await session.scalars(select(RulesList).order_by(RulesList.id))).all()


async def get_rules_list(session: AsyncSession, list_id: int):
    item = await session.scalar(
        select(RulesList).where(RulesList.id == list_id).options(selectinload(RulesList.rules))
    )
    if item is None:
        raise NotFound("RulesList not found")
    return item


async def create_rules_list(session: AsyncSession, data: RulesListCreate):
    await require(session, Group, data.group_id)
    item = RulesList(name=data.name, group_id=data.group_id, rules=[])
    session.add(item)
    await commit(session)
    return item


async def delete_rules_list(session: AsyncSession, list_id: int):
    item = await require(session, RulesList, list_id, for_update=True)
    await session.delete(item)
    await commit(session)


async def add_rule(session: AsyncSession, list_id: int, data: RuleCreate):
    await require(session, RulesList, list_id, for_update=True)
    rule = Rule(rules_list_id=list_id, rule=data.rule)
    session.add(rule)
    await commit(session)
    return rule


async def delete_rule(session: AsyncSession, list_id: int, rule_id: int):
    await require(session, RulesList, list_id, for_update=True)
    rule = await session.scalar(select(Rule).where(Rule.id == rule_id, Rule.rules_list_id == list_id))
    if rule is None:
        raise NotFound("Rule not found")
    await session.delete(rule)
    await commit(session)
