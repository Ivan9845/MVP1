# Предоставляет HTTP-операции чтения и изменения агрегата правил магазина.
from typing import Annotated

from fastapi import APIRouter, Path

from app.logic import rules
from app.routes import SessionDep
from app.validate.rules import RulesListCreate, RulesListRead, RulesRead, RulesReplace

router = APIRouter(prefix="/stores", tags=["store rules"])


# Возвращает весь агрегат правил доступного магазина.
@router.get("/{id}/rules", response_model=RulesRead)
async def get_rules(id: Annotated[int, Path(gt=0)], session: SessionDep):
    return await rules.get_rules(session, id)


# Создаёт для магазина один новый список правил в его группе.
@router.post("/{id}/rules", response_model=RulesListRead, status_code=201)
async def add_rules(id: Annotated[int, Path(gt=0)], data: RulesListCreate, session: SessionDep):
    return await rules.add_rules(session, id, data)


# Атомарно заменяет списки и правила магазина, проверяя все переданные ID.
@router.put("/{id}/rules", response_model=RulesRead)
async def replace_rules(id: Annotated[int, Path(gt=0)], data: RulesReplace, session: SessionDep):
    return await rules.replace_rules(session, id, data)
