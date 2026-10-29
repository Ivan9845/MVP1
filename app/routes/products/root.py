# Предоставляет HTTP-операции списка, создания, получения и изменения товаров.
from typing import Annotated

from fastapi import APIRouter, Path, Query

from app.logic import products
from app.routes import SessionDep
from app.validate.products import ProductCreate, ProductPage, ProductRead, ProductUpdate

router = APIRouter(prefix="/products", tags=["products"])


# Возвращает страницу доступных товаров с фильтрами и общим количеством.
@router.get("", response_model=ProductPage)
async def list_products(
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
    return await products.list_products(
        session,
        page_number=page_number,
        page_size=page_size,
        filter_ids=((filter_ids or []) + (plain_filter_ids or [])) or None,
        filter_names=((filter_names or []) + (plain_filter_names or [])) or None,
        filter_selector_ids=((filter_selector_ids or []) + (plain_filter_selector_ids or []))
        or None,
        filter_group_ids=((filter_group_ids or []) + (plain_filter_group_ids or [])) or None,
    )


# Проверяет связанные записи, создаёт товар и сохраняет его в БД.
@router.post("", response_model=ProductRead, status_code=201)
async def create_product(data: ProductCreate, session: SessionDep):
    return await products.create_product(session, data)


# Находит доступный товар по ID или сообщает об отсутствии.
@router.get("/{id}", response_model=ProductRead)
async def get_product(id: Annotated[int, Path(gt=0)], session: SessionDep):
    return await products.get_product(session, id)


# Изменяет данные товара после проверки его группы и связанной подборки.
@router.put("/{id}", response_model=ProductRead)
async def update_product(id: Annotated[int, Path(gt=0)], data: ProductUpdate, session: SessionDep):
    return await products.update_product(session, id, data)
