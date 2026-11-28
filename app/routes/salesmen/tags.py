# Предоставляет HTTP-операции просмотра и назначения тегов для продавцов.
from typing import Annotated

from fastapi import APIRouter, Path

from app.routes import SessionDep
from app.tags import service
from app.validate.tags import TagCreate, TagRead, TagsReplace

router = APIRouter(prefix="/salesmen", tags=["salesmen tags"])


# Возвращает теги доступной пользователю предметной записи.
@router.get("/{id}/tags", response_model=list[TagRead])
async def get_tags(id: Annotated[int, Path(gt=0)], session: SessionDep):
    return await service.get_tags(session, "salesmen", id)


# Полностью заменяет теги доступной записи одной транзакцией.
@router.put("/{id}/tags", response_model=list[TagRead])
async def replace_tags(id: Annotated[int, Path(gt=0)], data: TagsReplace, session: SessionDep):
    return await service.replace_tags(session, "salesmen", id, data.tags)


# Назначает доступной записи тег по имени без дублирования связи.
@router.post("/{id}/tags", response_model=list[TagRead])
async def add_tag(id: Annotated[int, Path(gt=0)], data: TagCreate, session: SessionDep):
    return await service.add_tag(session, "salesmen", id, data.name)
