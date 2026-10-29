# Предоставляет HTTP-операции чтения и создания достижений продавца.
from typing import Annotated

from fastapi import APIRouter, Path

from app.logic import achievements
from app.routes import SessionDep
from app.validate.achievements import AchievementCreate, AchievementRead

router = APIRouter(prefix="/salesmen", tags=["salesman achievements"])


# Возвращает достижения доступного пользователю продавца.
@router.get("/{id}/achievements", response_model=list[AchievementRead])
async def list_achievements(id: Annotated[int, Path(gt=0)], session: SessionDep):
    return await achievements.list_achievements(session, id)


# Создаёт достижение для доступного продавца и сохраняет его в БД.
@router.post("/{id}/achievements", response_model=AchievementRead, status_code=201)
async def create_achievement(
    id: Annotated[int, Path(gt=0)], data: AchievementCreate, session: SessionDep
):
    return await achievements.create_achievement(session, id, data)
