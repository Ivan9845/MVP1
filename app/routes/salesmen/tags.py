# Предоставляет HTTP-операции просмотра и назначения тегов для продавцов.
from typing import Annotated

from fastapi import APIRouter, Path

from app.routes import SessionDep
from app.tags import service
from app.validate.common import TagsReplace
from app.validate.tags import TagRead

router = APIRouter(prefix="/salesmen", tags=["salesmen tags"])


# Возвращает теги, используемые доступными записями выбранного типа.
@router.get("/tags", response_model=list[TagRead])
async def available_tags(session: SessionDep):
    return await service.available_tags(session, "salesmen")


# Возвращает теги доступной пользователю предметной записи.
@router.get("/{id}/tags", response_model=list[TagRead])
async def get_tags(id: Annotated[int, Path(gt=0)], session: SessionDep):
    return await service.get_tags(session, "salesmen", id)


# Полностью заменяет теги доступной записи одной транзакцией.
@router.put("/{id}/tags", response_model=list[TagRead])
async def replace_tags(id: Annotated[int, Path(gt=0)], data: TagsReplace, session: SessionDep):
    return await service.replace_tags(session, "salesmen", id, data.tags)


# Назначает существующий тег доступной записи без дублирования связи.
@router.post("/{id}/tags/{tag_id}", response_model=list[TagRead])
async def add_tag(
    id: Annotated[int, Path(gt=0)], tag_id: Annotated[int, Path(gt=0)], session: SessionDep
):
    return await service.add_tag(session, "salesmen", id, tag_id)
