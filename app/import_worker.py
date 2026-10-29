# Запускает отдельный ImportWorker: принимает CSV-задания и публикует результаты.
"""CSV ImportWorker: separate process, explicit system sessions, no HTTP imports."""

import asyncio
import logging

from faststream import AckPolicy, FastStream
from faststream.rabbit import RabbitMessage
from pydantic import ValidationError

from app.core.broker import IMPORT_QUEUE, RESULTS_QUEUE, create_broker
from app.core.config import ImportWorkerSettings
from app.core.db import Database
from app.imports.csv_reader import CsvImportError
from app.imports.products import InvalidImportMessage, import_products
from app.publishers.tasks import publish_import, publish_result
from app.validate.task_messages import ImportTaskMessage, TaskResult

logger = logging.getLogger(__name__)


# Выполняет импорт, управляет ограниченными повторами и подтверждением сообщения.
async def consume_import(body, message, broker, database, settings):
    try:
        task = (
            ImportTaskMessage.model_validate_json(body)
            if isinstance(body, (bytes, bytearray, str))
            else ImportTaskMessage.model_validate(body)
        )
    except ValidationError:
        logger.warning("invalid_import_message")
        await message.reject(requeue=False)
        return
    attempt = message.headers.get("x-import-attempt", 0)
    if type(attempt) is not int or not 0 <= attempt <= settings.import_max_retries:
        logger.warning("invalid_import_attempt task_id=%s", task.task_id)
        await message.reject(requeue=False)
        return
    try:
        outcome = await import_products(database, task, settings)
    except InvalidImportMessage:
        logger.warning(
            "import_source_task_mismatch task_id=%s import_source_id=%s",
            task.task_id,
            task.import_source_id,
        )
        await message.reject(requeue=False)
        return
    except CsvImportError as exc:
        outcome = TaskResult(task_id=task.task_id, status="failed", error=str(exc))
    except Exception as exc:
        logger.warning(
            "import_technical_error task_id=%s attempt=%s error_type=%s",
            task.task_id,
            attempt,
            type(exc).__name__,
        )
        if attempt < settings.import_max_retries:
            await asyncio.sleep(min(30, settings.rabbitmq_retry_delay * 2**attempt))
            try:
                await publish_import(
                    broker, task, timeout=settings.rabbitmq_publish_timeout, attempt=attempt + 1
                )
            except Exception:
                await message.nack(requeue=True)
            else:
                await message.ack()
            return
        outcome = TaskResult(
            task_id=task.task_id,
            status="failed",
            error="Import could not complete after technical retries",
        )
    try:
        await publish_result(broker, outcome, timeout=settings.rabbitmq_publish_timeout)
    except Exception as exc:
        logger.warning(
            "import_result_publish_retry task_id=%s error_type=%s", task.task_id, type(exc).__name__
        )
        await asyncio.sleep(settings.rabbitmq_retry_delay)
        await message.nack(requeue=True)
        return
    await message.ack()


# Создаёт брокер ImportWorker с prefetch из его собственной TOML-секции.
def create_worker(settings: ImportWorkerSettings, database):
    broker = create_broker(settings)

    # Передаёт входящее сообщение обработчику CSV-импорта.
    @broker.subscriber(
        IMPORT_QUEUE,
        ack_policy=AckPolicy.MANUAL,
    )
    async def receive(body, message: RabbitMessage):
        await consume_import(body, message, broker, database, settings)

    return broker


# Запускает ImportWorker с системной БД и освобождает её ресурсы при завершении.
async def run():
    settings = ImportWorkerSettings()
    database = Database(settings.database_url, schema=settings.database_schema)
    broker = create_worker(settings, database)
    application = FastStream(broker)

    # Подключает брокер и объявляет очередь результатов перед запуском ImportWorker.
    @application.on_startup
    async def declare_results():
        await broker.connect()
        await broker.declare_queue(RESULTS_QUEUE)

    try:
        await application.run()
    finally:
        await database.dispose()


if __name__ == "__main__":
    asyncio.run(run())
