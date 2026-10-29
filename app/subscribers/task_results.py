# Принимает результаты RabbitMQ, проверяет сообщения и управляет ACK/NACK.
import asyncio
import logging

from faststream import AckPolicy
from faststream.rabbit import RabbitMessage
from pydantic import ValidationError

from app.core.broker import RESULTS_QUEUE
from app.tasks.result import handle_result
from app.validate.task_messages import TaskResult

logger = logging.getLogger(__name__)


# Проверяет результат, сохраняет его и выполняет ACK либо отложенный NACK при ошибке.
async def consume_result(body, message, database, hub, retry_delay):
    try:
        result = (
            TaskResult.model_validate_json(body)
            if isinstance(body, (bytes, bytearray, str))
            else TaskResult.model_validate(body)
        )
    except ValidationError:
        logger.warning("invalid_task_result")
        await message.reject(requeue=False)
        return
    try:
        await handle_result(database, hub, result)
    except Exception as exc:
        logger.warning(
            "task_result_retry task_id=%s error_type=%s", result.task_id, type(exc).__name__
        )
        await asyncio.sleep(retry_delay)
        await message.nack(requeue=True)
        return
    await message.ack()


# Регистрирует в API subscriber общей очереди результатов задач.
def register_results(broker, database, hub, settings):
    # Передаёт сообщение из tasks.results общей обработке результата и ACK/NACK.
    @broker.subscriber(RESULTS_QUEUE, ack_policy=AckPolicy.MANUAL)
    async def receive(body, message: RabbitMessage):
        await consume_result(body, message, database, hub, settings.rabbitmq_retry_delay)
