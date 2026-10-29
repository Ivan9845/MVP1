# Настраивает FastStream, подключение к RabbitMQ и очереди заданий и результатов.
from faststream.rabbit import Channel, RabbitBroker, RabbitQueue

from app.core.config import BrokerSettings

ECHO_QUEUE = RabbitQueue("tasks.echo", durable=True)
RESULTS_QUEUE = RabbitQueue("tasks.results", durable=True)
IMPORT_QUEUE = RabbitQueue("tasks.import", durable=True)


# Передаёт обработчику сырые байты сообщения для явной проверки JSON и схемы.
def message_body(message):
    # Validate raw JSON inside the handler, so malformed JSON is rejected too.
    return message.body


# Создаёт RabbitBroker с подтверждениями публикации, prefetch и таймаутами.
def create_broker(settings: BrokerSettings) -> RabbitBroker:
    return RabbitBroker(
        settings.rabbitmq_url.get_secret_value(),
        timeout=settings.rabbitmq_publish_timeout,
        reconnect_interval=settings.rabbitmq_retry_delay,
        default_channel=Channel(
            prefetch_count=settings.rabbitmq_prefetch,
            publisher_confirms=True,
            on_return_raises=True,
        ),
        graceful_timeout=settings.rabbitmq_graceful_timeout,
        decoder=message_body,
    )


# Подключает RabbitMQ, объявляет durable-очереди и запускает subscribers.
async def start_broker(broker: RabbitBroker):
    await broker.connect()
    await broker.declare_queue(ECHO_QUEUE)
    await broker.declare_queue(RESULTS_QUEUE)
    await broker.declare_queue(IMPORT_QUEUE)
    await broker.start()
