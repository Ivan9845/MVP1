# Предоставляет HTTP-операции со списками правил и отдельными правилами.
from typing import Annotated

from fastapi import APIRouter, Path

from app.logic import rules
from app.routes import SessionDep
from app.validate.rules import (
    RuleCreate,
    RuleRead,
    RulesListCreate,
    RulesListRead,
    RulesListSummary,
)

router = APIRouter(prefix="/rules-lists", tags=["rules lists"])
PathId = Annotated[int, Path(gt=0)]


@router.get("", response_model=list[RulesListSummary])
async def list_rules_lists(session: SessionDep):
    return await rules.list_rules_lists(session)


@router.post("", response_model=RulesListRead, status_code=201)
async def create_rules_list(data: RulesListCreate, session: SessionDep):
    return await rules.create_rules_list(session, data)


@router.get("/{id}", response_model=RulesListRead)
async def get_rules_list(id: PathId, session: SessionDep):
    return await rules.get_rules_list(session, id)


@router.delete("/{id}", status_code=204)
async def delete_rules_list(id: PathId, session: SessionDep):
    await rules.delete_rules_list(session, id)


@router.post("/{id}/rules", response_model=RuleRead, status_code=201)
async def add_rule(id: PathId, data: RuleCreate, session: SessionDep):
    return await rules.add_rule(session, id, data)


@router.delete("/{id}/rules/{rule_id}", status_code=204)
async def delete_rule(id: PathId, rule_id: PathId, session: SessionDep):
    await rules.delete_rule(session, id, rule_id)
