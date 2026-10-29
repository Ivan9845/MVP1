# Сохраняет первый финальный результат задачи и после commit уведомляет инициатора.
import logging
from datetime import UTC, datetime

from sqlalchemy import select

from app.db.models import ImportSource, Task
from app.validate.task_messages import EchoResult, ImportProductsResult, TaskResult

logger = logging.getLogger(__name__)


# Сохраняет первый итог задачи и отправляет SSE инициатору после commit.
async def handle_result(database, hub, message: TaskResult) -> bool:
    async with database.system_session() as session:
        task = await session.scalar(
            select(Task).where(Task.id == message.task_id).with_for_update()
        )
        if task is None:
            logger.warning("task_result_missing task_id=%s", message.task_id)
            return False
        if task.status != "created":
            return False
        if task.type not in {"run", "import_products"}:
            logger.warning("task_result_unsupported task_id=%s", task.id)
            return False
        if task.type == "import_products":
            # Wait for any active import transaction before deciding its outcome.
            source = await session.scalar(
                select(ImportSource).where(ImportSource.task_id == task.id).with_for_update()
            )
            if source is None:
                logger.warning("task_result_missing_import task_id=%s", task.id)
                return False
            if source.imported_at is not None and message.status == "failed":
                # A commit acknowledgement may be lost during a DB outage. The
                # persisted marker wins over an exhausted technical retry budget.
                message = TaskResult(
                    task_id=task.id,
                    status="successful",
                    result=ImportProductsResult(
                        import_source_id=source.id, imported_rows=source.row_count
                    ),
                )
        if message.status == "successful":
            expected = EchoResult if task.type == "run" else ImportProductsResult
            if not isinstance(message.result, expected):
                logger.warning("task_result_wrong_payload task_id=%s", task.id)
                return False
            if task.type == "import_products":
                if (
                    source.id != message.result.import_source_id
                    or source.imported_at is None
                    or source.row_count != message.result.imported_rows
                ):
                    logger.warning("task_result_uncommitted_import task_id=%s", task.id)
                    return False
        task.status = message.status
        task.result = message.result.model_dump(mode="json") if message.result is not None else None
        task.error = message.error
        task.dt_lastupdate = datetime.now(UTC)
        user_id = task.created_by_user_id
        await session.commit()
    # A notification failure cannot roll back a committed result or force redelivery.
    if user_id is not None:
        try:
            hub.publish(user_id, {"task_id": message.task_id, "status": message.status})
        except Exception as exc:
            logger.warning(
                "task_notification_failed task_id=%s error_type=%s",
                message.task_id,
                type(exc).__name__,
            )
    return True
