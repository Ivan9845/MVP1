# Запускает отдельный EchoWorker для тестового выполнения задач через RabbitMQ.
"""Separate EchoWorker process; no PostgreSQL or HTTP imports."""

import asyncio
import logging
import random

from faststream import AckPolicy, FastStream
from faststream.rabbit import RabbitMessage
from pydantic import ValidationError

from app.core.broker import ECHO_QUEUE, RESULTS_QUEUE, create_broker
from app.core.config import EchoWorkerSettings
from app.publishers.tasks import publish_result
from app.validate.task_messages import EchoResult, TaskMessage, TaskResult

logger = logging.getLogger(__name__)


# Ждёт заданную случайную задержку и формирует успешный или ошибочный echo-результат.
async def echo(message: TaskMessage, settings: EchoWorkerSettings) -> TaskResult:
    await asyncio.sleep(random.uniform(settings.echo_min_delay, settings.echo_max_delay))
    if random.random() < settings.echo_fail_rate:
        return TaskResult(task_id=message.task_id, status="failed", error="Synthetic failure")
    return TaskResult(
        task_id=message.task_id, status="successful", result=EchoResult(message="Echo completed")
    )


# Проверяет echo-задание и подтверждает его после публикации результата.
async def consume_task(body, message, broker, settings):
    try:
        task = (
            TaskMessage.model_validate_json(body)
            if isinstance(body, (bytes, bytearray, str))
            else TaskMessage.model_validate(body)
        )
    except ValidationError:
        logger.warning("invalid_echo_task")
        await message.reject(requeue=False)
        return
    try:
        result = await echo(task, settings)
        await publish_result(broker, result, timeout=settings.rabbitmq_publish_timeout)
    except Exception as exc:
        logger.warning("echo_retry task_id=%s error_type=%s", task.task_id, type(exc).__name__)
        await asyncio.sleep(settings.rabbitmq_retry_delay)
        await message.nack(requeue=True)
        return
    await message.ack()


# Создаёт брокер EchoWorker и регистрирует обработчик очереди tasks.echo.
def create_worker(settings: EchoWorkerSettings):
    broker = create_broker(settings)

    # Передаёт входящее RabbitMQ-сообщение обработчику echo-задания.
    @broker.subscriber(ECHO_QUEUE, ack_policy=AckPolicy.MANUAL)
    async def receive(body, message: RabbitMessage):
        await consume_task(body, message, broker, settings)

    return broker


# Запускает отдельный процесс EchoWorker и его lifecycle FastStream.
def main():
    settings = EchoWorkerSettings()
    broker = create_worker(settings)
    application = FastStream(broker)

    # Подключает брокер и объявляет очередь результатов перед запуском EchoWorker.
    @application.on_startup
    async def declare_results():
        await broker.connect()
        await broker.declare_queue(RESULTS_QUEUE)

    asyncio.run(application.run())


if __name__ == "__main__":
    main()
