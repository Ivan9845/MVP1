# Предоставляет HTTP-операции списка, создания, получения и изменения продаж.
from typing import Annotated

from fastapi import APIRouter, Path, Query
from pydantic import AwareDatetime

from app.logic import sales
from app.routes import SessionDep
from app.validate.sales import SaleCreate, SalePage, SaleRead, SaleUpdate

router = APIRouter(prefix="/sales", tags=["sales"])


# Возвращает страницу доступных продаж с фильтрами, датами и общим количеством.
@router.get("", response_model=SalePage)
async def list_sales(
    session: SessionDep,
    page_number: Annotated[int, Query(ge=1)] = 1,
    page_size: Annotated[int, Query(gt=0, le=200)] = 20,
    dt_from: Annotated[AwareDatetime | None, Query()] = None,
    dt_to: Annotated[AwareDatetime | None, Query()] = None,
    filter_ids: Annotated[list[int] | None, Query(alias="filter_id[]")] = None,
    plain_filter_ids: Annotated[
        list[int] | None, Query(alias="filter_id", include_in_schema=False)
    ] = None,
    filter_product_ids: Annotated[list[int] | None, Query(alias="filter_product_id[]")] = None,
    plain_filter_product_ids: Annotated[
        list[int] | None, Query(alias="filter_product_id", include_in_schema=False)
    ] = None,
    filter_import_source_ids: Annotated[
        list[int] | None, Query(alias="filter_import_source_id[]")
    ] = None,
    plain_filter_import_source_ids: Annotated[
        list[int] | None, Query(alias="filter_import_source_id", include_in_schema=False)
    ] = None,
    filter_store_ids: Annotated[list[int] | None, Query(alias="filter_store_id[]")] = None,
    plain_filter_store_ids: Annotated[
        list[int] | None, Query(alias="filter_store_id", include_in_schema=False)
    ] = None,
    filter_dts: Annotated[list[AwareDatetime] | None, Query(alias="filter_dt[]")] = None,
    plain_filter_dts: Annotated[
        list[AwareDatetime] | None, Query(alias="filter_dt", include_in_schema=False)
    ] = None,
    filter_group_ids: Annotated[list[int] | None, Query(alias="filter_group_id[]")] = None,
    plain_filter_group_ids: Annotated[
        list[int] | None, Query(alias="filter_group_id", include_in_schema=False)
    ] = None,
):
    return await sales.list_sales(
        session,
        page_number=page_number,
        page_size=page_size,
        dt_from=dt_from,
        dt_to=dt_to,
        filter_ids=((filter_ids or []) + (plain_filter_ids or [])) or None,
        filter_product_ids=((filter_product_ids or []) + (plain_filter_product_ids or [])) or None,
        filter_import_source_ids=(
            (filter_import_source_ids or []) + (plain_filter_import_source_ids or [])
        )
        or None,
        filter_store_ids=((filter_store_ids or []) + (plain_filter_store_ids or [])) or None,
        filter_dts=((filter_dts or []) + (plain_filter_dts or [])) or None,
        filter_group_ids=((filter_group_ids or []) + (plain_filter_group_ids or [])) or None,
    )


# Создаёт продажу после проверки товара, источника и магазинов.
@router.post("", response_model=SaleRead, status_code=201)
async def create_sale(data: SaleCreate, session: SessionDep):
    return SaleRead.from_sale(await sales.create_sale(session, data))


# Находит доступную продажу с магазинами и при необходимости блокирует запись.
@router.get("/{id}", response_model=SaleRead)
async def get_sale(id: Annotated[int, Path(gt=0)], session: SessionDep):
    return SaleRead.from_sale(await sales.get_sale(session, id))


# Изменяет продажу и полностью заменяет её связи с магазинами.
@router.put("/{id}", response_model=SaleRead)
async def update_sale(id: Annotated[int, Path(gt=0)], data: SaleUpdate, session: SessionDep):
    return SaleRead.from_sale(await sales.update_sale(session, id, data))
