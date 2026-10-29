# Предоставляет HTTP-операции списка, создания, получения и изменения продавцов.
from typing import Annotated

from fastapi import APIRouter, Path, Query

from app.logic import salesmen
from app.routes import SessionDep
from app.validate.salesmen import SalesmanCreate, SalesmanPage, SalesmanRead, SalesmanUpdate

router = APIRouter(prefix="/salesmen", tags=["salesmen"])


# Возвращает страницу доступных продавцов с фильтрами и общим количеством.
@router.get("", response_model=SalesmanPage)
async def list_salesmen(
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
    filter_selector_ids: Annotated[
        list[int] | None, Query(alias="filter_store_selector_id[]")
    ] = None,
    plain_filter_selector_ids: Annotated[
        list[int] | None, Query(alias="filter_store_selector_id", include_in_schema=False)
    ] = None,
    filter_group_ids: Annotated[list[int] | None, Query(alias="filter_group_id[]")] = None,
    plain_filter_group_ids: Annotated[
        list[int] | None, Query(alias="filter_group_id", include_in_schema=False)
    ] = None,
):
    return await salesmen.list_salesmen(
        session,
        page_number=page_number,
        page_size=page_size,
        filter_ids=((filter_ids or []) + (plain_filter_ids or [])) or None,
        filter_names=((filter_names or []) + (plain_filter_names or [])) or None,
        filter_selector_ids=((filter_selector_ids or []) + (plain_filter_selector_ids or []))
        or None,
        filter_group_ids=((filter_group_ids or []) + (plain_filter_group_ids or [])) or None,
    )


# Проверяет группу и подборку, создаёт продавца и сохраняет его в БД.
@router.post("", response_model=SalesmanRead, status_code=201)
async def create_salesman(data: SalesmanCreate, session: SessionDep):
    return await salesmen.create_salesman(session, data)


# Находит доступного продавца по ID или сообщает об отсутствии.
@router.get("/{id}", response_model=SalesmanRead)
async def get_salesman(id: Annotated[int, Path(gt=0)], session: SessionDep):
    return await salesmen.get_salesman(session, id)


# Изменяет данные продавца после проверки связанных записей.
@router.put("/{id}", response_model=SalesmanRead)
async def update_salesman(
    id: Annotated[int, Path(gt=0)], data: SalesmanUpdate, session: SessionDep
):
    return await salesmen.update_salesman(session, id, data)
