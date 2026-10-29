# Публикует задания и результаты в RabbitMQ с подтверждением доставки и таймаутом.
import asyncio

from faststream.rabbit import RabbitBroker

from app.core.broker import ECHO_QUEUE, IMPORT_QUEUE, RESULTS_QUEUE
from app.validate.task_messages import ImportTaskMessage, TaskMessage, TaskResult


# Публикует import-задание с номером попытки и ожидает подтверждения RabbitMQ.
async def publish_import(
    broker: RabbitBroker, message: ImportTaskMessage, *, timeout: float, attempt: int = 0
):
    async with asyncio.timeout(timeout):
        return await broker.publish(
            message.model_dump(mode="json"),
            IMPORT_QUEUE,
            persist=True,
            mandatory=True,
            timeout=timeout,
            message_id=str(message.task_id),
            headers={"x-import-attempt": attempt},
        )


# Публикует echo-задание с ограничением времени ожидания RabbitMQ.
async def publish_task(broker: RabbitBroker, message: TaskMessage, *, timeout: float):
    async with asyncio.timeout(timeout):
        return await broker.publish(
            message.model_dump(mode="json"),
            ECHO_QUEUE,
            persist=True,
            mandatory=True,
            timeout=timeout,
            message_id=str(message.task_id),
        )


# Публикует финальный результат задачи и ожидает подтверждения RabbitMQ.
async def publish_result(broker: RabbitBroker, message: TaskResult, *, timeout: float):
    async with asyncio.timeout(timeout):
        return await broker.publish(
            message.model_dump(mode="json"),
            RESULTS_QUEUE,
            persist=True,
            mandatory=True,
            timeout=timeout,
            message_id=str(message.task_id),
        )
