# Формирует HTTP SSE-поток с событиями, keepalive и очисткой отключённых клиентов.
import asyncio
import json
import time

from app.notifications.hub import NotificationHub


# Выдаёт персональные SSE-события и keepalive до отключения или истечения JWT.
async def event_stream(
    request, hub: NotificationHub, user_id: int, *, keepalive: float, expires_at: float
):
    queue = hub.subscribe(user_id)
    try:
        yield ": connected\n\n"
        while not hub.closed and time.time() < expires_at:
            if await request.is_disconnected():
                break
            try:
                event = await asyncio.wait_for(
                    queue.get(), min(keepalive, max(0.001, expires_at - time.time()))
                )
            except TimeoutError:
                yield ": keepalive\n\n"
                continue
            if event is None or time.time() >= expires_at:
                break
            yield "event: task.updated\ndata: " + json.dumps(event, separators=(",", ":")) + "\n\n"
    finally:
        hub.unsubscribe(user_id, queue)
