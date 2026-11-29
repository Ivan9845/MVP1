# Предоставляет HTTP-операции списка, создания, получения и изменения магазинов.
from typing import Annotated

from fastapi import APIRouter, Path, Query

from app.logic import stores
from app.routes import SessionDep
from app.validate.stores import StoreCreate, StorePage, StoreUpdate, StoreWithRulesRead

router = APIRouter(prefix="/stores", tags=["stores"])


# Возвращает страницу доступных магазинов с фильтрами и общим количеством.
@router.get("", response_model=StorePage)
async def list_stores(
    session: SessionDep,
    page_number: Annotated[int, Query(ge=1)] = 1,
    page_size: Annotated[int, Query(gt=0, le=200)] = 20,
    filter_ids: Annotated[list[int] | None, Query(alias="filter_id[]")] = None,
    filter_addresses: Annotated[list[str] | None, Query(alias="filter_address[]")] = None,
    plain_ids: Annotated[
        list[int] | None, Query(alias="filter_id", include_in_schema=False)
    ] = None,
    plain_addresses: Annotated[
        list[str] | None, Query(alias="filter_address", include_in_schema=False)
    ] = None,
):
    return await stores.list_stores(
        session,
        page_number=page_number,
        page_size=page_size,
        filter_ids=((filter_ids or []) + (plain_ids or [])) or None,
        filter_addresses=((filter_addresses or []) + (plain_addresses or [])) or None,
    )


# Проверяет группу, создаёт магазин и сохраняет его в БД.
@router.post("", response_model=StoreWithRulesRead, status_code=201)
async def create_store(data: StoreCreate, session: SessionDep):
    return await stores.create_store(session, data)


# Находит доступный магазин по ID или сообщает об отсутствии.
@router.get("/{id}", response_model=StoreWithRulesRead)
async def get_store(id: Annotated[int, Path(gt=0)], session: SessionDep):
    return await stores.get_store(session, id)


# Изменяет адрес, группу и назначенный список правил доступного магазина.
@router.put("/{id}", response_model=StoreWithRulesRead)
async def update_store(id: Annotated[int, Path(gt=0)], data: StoreUpdate, session: SessionDep):
    return await stores.update_store(session, id, data)
