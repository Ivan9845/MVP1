# Имитирует RabbitMQ в тестах CRUD и записывает отправленные сообщения.
class RecordingBroker:
    """Only CRUD tests use this stub; real RabbitMQ tests have their own isolated vhost."""

    # Готовит список публикаций и управляемые флаги тестового брокера.
    def __init__(self):
        self.messages = []
        self.failure = False
        self.started = False
        self.stopped = False

    # Возвращает обработчик без регистрации подписки на настоящий RabbitMQ.
    def subscriber(self, *args, **kwargs):
        return lambda handler: handler

    # Имитирует подключение к RabbitMQ без сетевых операций.
    async def connect(self):
        pass

    # Имитирует объявление очереди без настоящего RabbitMQ.
    async def declare_queue(self, queue):
        pass

    # Отмечает запуск тестового брокера.
    async def start(self):
        self.started = True

    # Отмечает остановку тестового брокера.
    async def stop(self):
        self.stopped = True

    # Записывает публикацию или имитирует недоступность RabbitMQ.
    async def publish(self, body, queue, **kwargs):
        if self.failure:
            raise ConnectionError("Synthetic broker failure")
        self.messages.append((body, queue, kwargs))
        return True
