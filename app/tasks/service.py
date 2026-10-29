# Читает задачи с фильтрами, пагинацией и проверкой связи с нужным типом ресурса.
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.access import scoped_any
from app.db.errors import NotFound
from app.db.models import Product, Sale, Salesman, Store, Task
from app.db.queries import text_filter
from app.tasks.create import create_task as create_task
from app.tasks.create import retry_task as retry_task
from app.validate.tasks import TaskPage, TaskRead

_MODELS = {"stores": Store, "products": Product, "sales": Sale, "salesmen": Salesman}


# Возвращает страницу видимых задач с фильтрами и связью с нужным типом ресурса.
async def list_tasks(
    session: AsyncSession,
    resource: str,
    *,
    page_number: int,
    page_size: int,
    filter_ids=None,
    filter_types=None,
    filter_statuses=None,
    filter_entity_ids=None,
):
    model = _MODELS[resource]
    relation = getattr(Task, model.__tablename__)
    filters = [scoped_any(session, relation)]
    if filter_ids is not None:
        filters.append(Task.id.in_(filter_ids))
    if filter_types is not None:
        filters.append(text_filter(Task.type, filter_types))
    if filter_statuses is not None:
        filters.append(Task.status.in_(filter_statuses))
    if filter_entity_ids is not None:
        filters.append(scoped_any(session, relation, model.id.in_(filter_entity_ids)))
    total = await session.scalar(select(func.count()).select_from(Task).where(*filters))
    rows = (
        await session.scalars(
            select(Task)
            .where(*filters)
            .order_by(Task.id)
            .offset((page_number - 1) * page_size)
            .limit(page_size)
        )
    ).all()
    return TaskPage(
        items=[TaskRead.model_validate(row) for row in rows],
        page_number=page_number,
        page_size=page_size,
        total=total,
    )


# Находит видимую задачу по ID и проверяет связь с нужным типом ресурса.
async def get_task(session: AsyncSession, resource: str, id: int):
    model = _MODELS[resource]
    task = await session.scalar(
        select(Task).where(Task.id == id, scoped_any(session, getattr(Task, model.__tablename__)))
    )
    if task is None:
        raise NotFound("Task for this resource type not found")
    return task
