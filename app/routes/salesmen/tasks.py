# Предоставляет HTTP-операции создания, чтения и повторной отправки задач для продавцов.
from typing import Annotated

from fastapi import APIRouter, Path, Query

from app.routes import SessionDep, TaskDispatcherDep
from app.tasks import service
from app.validate.tasks import SalesmanTaskCreate, TaskPage, TaskRead, TaskStatus

router = APIRouter(prefix="/salesmen/tasks", tags=["salesmen tasks"])


# Возвращает страницу видимых задач с фильтрами и связью с нужным типом ресурса.
@router.get("", response_model=TaskPage)
async def list_tasks(
    session: SessionDep,
    page_number: Annotated[int, Query(ge=1)] = 1,
    page_size: Annotated[int, Query(gt=0, le=200)] = 20,
    filter_ids: Annotated[list[int] | None, Query(alias="filter_id[]")] = None,
    plain_filter_ids: Annotated[
        list[int] | None, Query(alias="filter_id", include_in_schema=False)
    ] = None,
    filter_types: Annotated[list[str] | None, Query(alias="filter_type[]")] = None,
    plain_filter_types: Annotated[
        list[str] | None, Query(alias="filter_type", include_in_schema=False)
    ] = None,
    filter_statuses: Annotated[list[TaskStatus] | None, Query(alias="filter_status[]")] = None,
    plain_filter_statuses: Annotated[
        list[TaskStatus] | None, Query(alias="filter_status", include_in_schema=False)
    ] = None,
    filter_entity_ids: Annotated[list[int] | None, Query(alias="filter_salesman_id[]")] = None,
    plain_filter_entity_ids: Annotated[
        list[int] | None, Query(alias="filter_salesman_id", include_in_schema=False)
    ] = None,
):
    return await service.list_tasks(
        session,
        "salesmen",
        page_number=page_number,
        page_size=page_size,
        filter_ids=((filter_ids or []) + (plain_filter_ids or [])) or None,
        filter_types=((filter_types or []) + (plain_filter_types or [])) or None,
        filter_statuses=((filter_statuses or []) + (plain_filter_statuses or [])) or None,
        filter_entity_ids=((filter_entity_ids or []) + (plain_filter_entity_ids or [])) or None,
    )


# Создаёт задачу для доступного объекта и отправляет её в RabbitMQ после commit.
@router.post("", response_model=TaskRead, status_code=201)
async def create_task(data: SalesmanTaskCreate, session: SessionDep, dispatcher: TaskDispatcherDep):
    return await service.create_task(session, "salesmen", data.salesman_id, data.type, dispatcher)


# Находит видимую задачу по ID и проверяет связь с нужным типом ресурса.
@router.get("/{id}", response_model=TaskRead)
async def get_task(id: Annotated[int, Path(gt=0)], session: SessionDep):
    return await service.get_task(session, "salesmen", id)


# Повторно отправляет существующую задачу, если её состояние и права это разрешают.
@router.post("/{id}/retry", response_model=TaskRead)
async def retry_task(
    id: Annotated[int, Path(gt=0)], session: SessionDep, dispatcher: TaskDispatcherDep
):
    return await service.retry_task(session, "salesmen", id, dispatcher)
