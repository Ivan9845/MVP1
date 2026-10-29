# Предоставляет HTTP-доступ к общему справочнику тегов.
from typing import Annotated

from fastapi import APIRouter, Query

from app.auth.current_user import CurrentAdmin
from app.routes import SessionDep
from app.tags import service
from app.validate.tags import TagCreate, TagPage, TagRead

router = APIRouter(prefix="/tags", tags=["tags"])


# Возвращает страницу общего справочника тегов с фильтрами.
@router.get("", response_model=TagPage)
async def list_tags(
    session: SessionDep,
    page_number: Annotated[int, Query(ge=1)] = 1,
    page_size: Annotated[int, Query(gt=0, le=200)] = 20,
    filter_ids: Annotated[list[int] | None, Query(alias="filter_id[]")] = None,
    plain_filter_ids: Annotated[
        list[int] | None, Query(alias="filter_id", include_in_schema=False)
    ] = None,
    filter_names: Annotated[list[str] | None, Query(alias="filter_name[]")] = None,
    plain_filter_names: Annotated[
        list[str] | None, Query(alias="filter_name", include_in_schema=False)
    ] = None,
):
    return await service.list_tags(
        session,
        page_number=page_number,
        page_size=page_size,
        filter_ids=((filter_ids or []) + (plain_filter_ids or [])) or None,
        filter_names=((filter_names or []) + (plain_filter_names or [])) or None,
    )


# Создаёт тег в общем справочнике после проверки административных прав.
@router.post("", response_model=TagRead, status_code=201)
async def create_tag(data: TagCreate, session: SessionDep, context: CurrentAdmin):
    return await service.create_tag(session, data)
