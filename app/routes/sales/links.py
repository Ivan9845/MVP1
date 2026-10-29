# Предоставляет HTTP-операции просмотра и изменения магазинов продажи.
from typing import Annotated

from fastapi import APIRouter, Path

from app.logic import sales
from app.routes import SessionDep
from app.validate.common import StoresReplace
from app.validate.stores import StoreRead

router = APIRouter(prefix="/sales", tags=["sales stores"])


# Возвращает магазины, связанные с доступной продажей.
@router.get("/{id}/stores", response_model=list[StoreRead])
async def get_stores(id: Annotated[int, Path(gt=0)], session: SessionDep):
    return await sales.get_stores(session, id)


# Полностью заменяет магазины продажи одной транзакцией.
@router.put("/{id}/stores", response_model=list[StoreRead])
async def replace_stores(id: Annotated[int, Path(gt=0)], data: StoresReplace, session: SessionDep):
    return await sales.replace_stores(session, id, data.stores)


# Добавляет доступный магазин к продаже без дублирования связи.
@router.post("/{id}/stores/{store_id}", response_model=list[StoreRead])
async def add_store(
    id: Annotated[int, Path(gt=0)], store_id: Annotated[int, Path(gt=0)], session: SessionDep
):
    return await sales.add_store(session, id, store_id)
