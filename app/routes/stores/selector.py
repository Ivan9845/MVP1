# Предоставляет HTTP-операции с подборками магазинов и полной заменой их состава.
from typing import Annotated

from fastapi import APIRouter, Path, Query

from app.logic import stores
from app.routes import SessionDep
from app.validate.stores import SelectorCreate, SelectorPage, SelectorRead, SelectorUpdate

router = APIRouter(prefix="/stores/selector", tags=["store selectors"])


# Возвращает страницу подборок магазинов с фильтрами и общим количеством.
@router.get("", response_model=SelectorPage)
async def list_selectors(
    session: SessionDep,
    page_number: Annotated[int, Query(ge=1)] = 1,
    page_size: Annotated[int, Query(gt=0, le=200)] = 20,
    filter_ids: Annotated[list[int] | None, Query(alias="filter_id[]")] = None,
    filter_names: Annotated[list[str] | None, Query(alias="filter_name[]")] = None,
    plain_ids: Annotated[
        list[int] | None, Query(alias="filter_id", include_in_schema=False)
    ] = None,
    plain_names: Annotated[
        list[str] | None, Query(alias="filter_name", include_in_schema=False)
    ] = None,
):
    return await stores.list_selectors(
        session,
        page_number=page_number,
        page_size=page_size,
        filter_ids=((filter_ids or []) + (plain_ids or [])) or None,
        filter_names=((filter_names or []) + (plain_names or [])) or None,
    )


# Создаёт подборку и связывает её с указанными ID магазинов.
@router.post("", response_model=SelectorRead, status_code=201)
async def create_selector(data: SelectorCreate, session: SessionDep):
    return await stores.create_selector(session, data)


# Возвращает доступную подборку с ID магазинов.
@router.get("/{id}", response_model=SelectorRead)
async def get_selector(id: Annotated[int, Path(gt=0)], session: SessionDep):
    return await stores.get_selector(session, id)


# Изменяет подборку и полностью заменяет список её магазинов.
@router.put("/{id}", response_model=SelectorRead)
async def update_selector(
    id: Annotated[int, Path(gt=0)], data: SelectorUpdate, session: SessionDep
):
    return await stores.update_selector(session, id, data)
