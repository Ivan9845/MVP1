# Создаёт задачи, отправляет их после commit и сохраняет диагностику публикации.
import logging
from datetime import UTC, datetime

from app.auth.permissions import require_admin
from app.db.access import session_context
from app.db.errors import InvalidInput
from app.db.models import Group, Product, Sale, Salesman, Store, Task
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
    # Сохраняет ID записей для ответа об ошибке публикации.
    def __init__(self, task_id: int, *, import_source_id: int | None = None):
        self.task_id = task_id
        self.import_source_id = import_source_id


class TaskDispatcher:
    """Публикует новые сохранённые задачи и отдельно записывает подтверждение."""

    def __init__(self, database, broker, timeout: float):
        self.database = database
        self.broker = broker
        self.timeout = timeout

    # Публикует нужный тип задания и сохраняет подтверждение либо безопасную диагностику.
    async def send(self, message: TaskMessage | ImportTaskMessage) -> TaskRead:
        task_id = message.task_id
        import_source_id = (
            message.import_source_id if isinstance(message, ImportTaskMessage) else None
        )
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
                    error="RabbitMQ publication failed; delivery may be uncertain.",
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
            raise PublishUnavailable(task_id, import_source_id=import_source_id) from None
        try:
            return await self._record(task_id)
        except Exception as exc:
            logger.warning(
                "task_delivery_record_failed task_id=%s error_type=%s", task_id, type(exc).__name__
            )
            raise PublishUnavailable(task_id, import_source_id=import_source_id) from None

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
    model, entity_type = _MODELS[resource]
    entity = await require(session, model, entity_id, for_update=True)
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
    return await dispatcher.send(
        TaskMessage(task_id=task.id, type=type, entity_type=entity_type, entity_id=entity_id)
    )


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
