# Хранит ограниченные очереди SSE-подключений и рассылает персональные события.
import asyncio


class NotificationHub:
    """One process/event loop. Slow clients drop oldest events; PostgreSQL is authoritative."""

    # Готовит реестр подключений и ограничение размера очереди каждого клиента.
    def __init__(self, queue_size: int = 100):
        self.queue_size = queue_size
        self.queues: dict[int, set[asyncio.Queue]] = {}
        self.closed = False

    # Создаёт ограниченную очередь для нового SSE-подключения пользователя.
    def subscribe(self, user_id: int) -> asyncio.Queue:
        queue = asyncio.Queue(maxsize=self.queue_size)
        if self.closed:
            queue.put_nowait(None)
        else:
            self.queues.setdefault(user_id, set()).add(queue)
        return queue

    # Удаляет отключённого клиента и очищает пустую запись пользователя.
    def unsubscribe(self, user_id: int, queue: asyncio.Queue):
        connections = self.queues.get(user_id)
        if connections is not None:
            connections.discard(queue)
            if not connections:
                self.queues.pop(user_id, None)

    # Добавляет событие без ожидания, удаляя самое старое при переполнении очереди.
    @staticmethod
    def _put(queue, event):
        if queue.full():
            queue.get_nowait()
        queue.put_nowait(event)

    # Рассылает событие всем активным подключениям указанного пользователя.
    def publish(self, user_id: int, event: dict):
        if not self.closed:
            for queue in tuple(self.queues.get(user_id, ())):
                self._put(queue, dict(event))

    # Завершает активные SSE-потоки и очищает реестр подключений.
    def close(self):
        self.closed = True
        for connections in self.queues.values():
            for queue in connections:
                self._put(queue, None)
        self.queues.clear()
