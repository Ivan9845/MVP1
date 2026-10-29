# Создаёт задачи и отправляет их после commit; поддерживает диагностику и ручной retry.
import asyncio
import logging
from datetime import UTC, datetime
from weakref import WeakValueDictionary

from sqlalchemy import select

from app.auth.permissions import require_admin
from app.db.access import scoped_any, session_context
from app.db.errors import Conflict, InvalidInput, NotFound, PermissionDenied
from app.db.models import Group, ImportSource, Product, Sale, Salesman, Store, Task
from app.db.queries import commit, require
from app.publishers.tasks import publish_import, publish_task
from app.validate.task_messages import ImportTaskMessage, TaskMessage
from app.validate.tasks import TaskRead

logger = logging.getLogger(__name__)
_MODELS = {
    "stores": (Store, "store"),
    "products": (Product, "product"),
    "sales": (Sale, "sale"),
    "salesmen": (Salesman, "salesman"),
}


class PublishUnavailable(Exception):
    # Сохраняет ID задачи и адрес retry для ответа об ошибке публикации.
    def __init__(self, task_id: int, resource: str, *, import_source_id: int | None = None):
        self.task_id = task_id
        self.import_source_id = import_source_id
        self.retry_url = (
            f"/import/{import_source_id}/retry"
            if import_source_id is not None
            else f"/{resource}/tasks/{task_id}/retry"
        )


class TaskDispatcher:
    """Concrete task delivery service for the single API process; no DB transaction while publishing."""

    # Сохраняет БД, брокер, таймаут и блокировки повторной отправки задач.
    def __init__(self, database, broker, timeout: float):
        self.database = database
        self.broker = broker
        self.timeout = timeout
        self.locks = WeakValueDictionary()

    # Проверяет доступ и состояние echo-задачи и публикует её без DB-транзакции.
    async def send(self, session, resource: str, task_id: int):
        lock = self.locks.setdefault(task_id, asyncio.Lock())
        async with lock:
            model, entity_type = _MODELS[resource]
            context = session_context(session)
            task = await session.scalar(
                select(Task)
                .where(Task.id == task_id, scoped_any(session, getattr(Task, resource)))
                .execution_options(populate_existing=True)
            )
            if task is None:
                raise NotFound("Task for this resource type not found")
            if not context.is_admin and task.created_by_user_id != context.user_id:
                raise PermissionDenied("Only the initiator or an administrator may retry a task")
            if task.type != "run":
                raise InvalidInput("Only task type 'run' has a worker")
            if task.status != "created" or task.dt_published is not None:
                raise Conflict("Task is already published or completed")
            entity_id = await session.scalar(
                select(model.id)
                .join(model.tasks)
                .where(Task.id == task_id)
                .order_by(model.id)
                .limit(1)
            )
            if entity_id is None:
                raise NotFound("Task entity not found")
            message = TaskMessage(
                task_id=task.id, type=task.type, entity_type=entity_type, entity_id=entity_id
            )
            await session.commit()
            # PostgreSQL locks and connection have been released before network I/O.
            return await self._deliver(message, resource)

    # Проверяет import-задачу источника и отправляет её без создания новой записи.
    async def send_import(self, session, source_id: int):
        require_admin(session_context(session))
        source = await require(session, ImportSource, source_id)
        if source.task_id is None or source.type != "products":
            raise InvalidInput("This source has no supported import task")
        task_id = source.task_id
        lock = self.locks.setdefault(task_id, asyncio.Lock())
        async with lock:
            task = await session.scalar(
                select(Task).where(Task.id == task_id).execution_options(populate_existing=True)
            )
            if task is None or task.type != "import_products":
                raise NotFound("Import task not found")
            if task.status != "created" or task.dt_published is not None:
                raise Conflict("Task is already published or completed")
            message = ImportTaskMessage(task_id=task_id, import_source_id=source_id)
            await session.commit()
            return await self._deliver(message, "import", import_source_id=source_id)

    # Публикует нужный тип задания и сохраняет подтверждение либо безопасную диагностику.
    async def _deliver(self, message, resource, *, import_source_id=None):
        task_id = message.task_id
        try:
            if isinstance(message, ImportTaskMessage):
                await publish_import(self.broker, message, timeout=self.timeout)
            else:
                await publish_task(self.broker, message, timeout=self.timeout)
        except Exception as exc:
            # Do not persist exception strings: broker URLs may contain credentials.
            try:
                await self._record(
                    task_id,
                    error="RabbitMQ publication failed; delivery may be uncertain. Retry is available.",
                )
            except Exception as record_error:
                logger.warning(
                    "task_delivery_record_failed task_id=%s error_type=%s",
                    task_id,
                    type(record_error).__name__,
                )
            logger.warning(
                "task_publish_failed task_id=%s error_type=%s", task_id, type(exc).__name__
            )
            raise PublishUnavailable(task_id, resource, import_source_id=import_source_id) from None
        try:
            return await self._record(task_id)
        except Exception as exc:
            logger.warning(
                "task_delivery_record_failed task_id=%s error_type=%s", task_id, type(exc).__name__
            )
            raise PublishUnavailable(task_id, resource, import_source_id=import_source_id) from None

    # Сохраняет технический итог публикации в явно системной транзакции.
    async def _record(self, task_id: int, *, error: str | None = None):
        # This narrow technical write uses only the ID already authorised above.
        async with self.database.system_session() as session:
            task = await require(session, Task, task_id, for_update=True)
            task.publish_error = error
            if error is None:
                task.dt_published = datetime.now(UTC)
            task.dt_lastupdate = datetime.now(UTC)
            await session.commit()
            return TaskRead.model_validate(task)


# Создаёт задачу для доступного объекта и отправляет её в RabbitMQ после commit.
async def create_task(
    session, resource: str, entity_id: int, type: str, dispatcher: TaskDispatcher
):
    if type != "run":
        raise InvalidInput("Only task type 'run' has a worker")
    model, _ = _MODELS[resource]
    entity = await require(session, model, entity_id)
    context = session_context(session)
    now = datetime.now(UTC)
    task = Task(
        type=type,
        status="created",
        group_id=entity.group_id,
        created_by_user_id=context.user_id,
        dt_create=now,
        dt_lastupdate=now,
        **{resource: [entity]},
    )
    session.add(task)
    await commit(session)
    return await dispatcher.send(session, resource, task.id)


# Повторно отправляет существующую задачу, если её состояние и права это разрешают.
async def retry_task(session, resource: str, id: int, dispatcher: TaskDispatcher):
    return await dispatcher.send(session, resource, id)


# Готовит import-задачу от текущего admin в указанной существующей группе.
async def new_import_task(session, group_id: int):
    context = session_context(session)
    require_admin(context)
    await require(session, Group, group_id)
    task = Task(
        type="import_products",
        status="created",
        group_id=group_id,
        created_by_user_id=context.user_id,
    )
    session.add(task)
    return task
