# Проверяет реальный цикл EchoWorker, RabbitMQ, PostgreSQL и персонального HTTP SSE.
"""Real broker + separate python -m EchoWorker + API/subscriber/SSE in one event loop."""

import asyncio
import json
import os
import socket
import sys
import time
from contextlib import asynccontextmanager
from urllib.parse import unquote, urlparse

import aio_pika
import httpx
import pytest
import uvicorn
from pydantic import SecretStr
from sqlalchemy.exc import OperationalError

from app.core.broker import ECHO_QUEUE, IMPORT_QUEUE, RESULTS_QUEUE
from app.core.config import Settings
from app.main import create_app
from app.publishers.tasks import publish_result
from app.subscribers import task_results
from app.validate.task_messages import EchoResult, TaskResult

pytestmark = pytest.mark.integration


# Ожидает выполнения асинхронного условия в пределах заданного таймаута.
async def until(predicate, *, timeout=10):
    async with asyncio.timeout(timeout):
        while not await predicate():
            await asyncio.sleep(0.02)


# Открывает отдельный test-vhost RabbitMQ и очищает только его тестовые очереди.
@pytest.fixture
async def rabbit_connection():
    url = os.getenv("TEST_RABBITMQ_URL", "")
    if not url or not unquote(urlparse(url).path).rstrip("/").endswith("_test"):
        pytest.fail(
            "Set TEST_RABBITMQ_URL to an isolated disposable RabbitMQ vhost ending in _test"
        )
    connection = await aio_pika.connect_robust(url)
    channel = await connection.channel(publisher_confirms=True)
    try:
        for name in (ECHO_QUEUE.name, RESULTS_QUEUE.name, IMPORT_QUEUE.name):
            queue = await channel.declare_queue(name, durable=True)
            assert queue.declaration_result.consumer_count == 0, (
                "Test vhost already has consumers; use an isolated vhost"
            )
            await queue.purge()
        yield connection, channel, url
    finally:
        await channel.close()
        await connection.close()


# Запускает настоящий HTTP API с subscriber и SSE в event loop интеграционного теста.
@pytest.fixture
async def real_api(db, rabbit_connection, tmp_path):
    _, _, url = rabbit_connection
    settings = Settings(
        database_url=os.environ["TEST_DATABASE_URL"],
        environment="test",
        rabbitmq_url=SecretStr(url),
        rabbitmq_retry_delay=0.1,
        sse_keepalive_seconds=0.1,
        upload_dir=tmp_path / "uploads",
        _env_file=None,
    )
    application = create_app(settings, database=db)
    listener = socket.socket()
    listener.bind(("127.0.0.1", 0))
    listener.listen()
    listener.setblocking(False)
    port = listener.getsockname()[1]
    server = uvicorn.Server(
        uvicorn.Config(application, log_level="error", timeout_graceful_shutdown=2)
    )
    running = asyncio.create_task(server.serve(sockets=[listener]))
    try:
        # Проверяет запуск HTTP-сервера и сообщает об ошибке startup.
        async def started():
            if running.done():
                await running
                raise AssertionError("API did not start")
            return server.started

        await until(started)
        async with httpx.AsyncClient(
            base_url=f"http://127.0.0.1:{port}", timeout=5, trust_env=False
        ) as client:
            yield application, client
    finally:
        server.should_exit = True
        await asyncio.wait_for(running, 10)
        listener.close()
        assert application.state.notification_hub.closed


# Запускает отдельный EchoWorker с заданным исходом и останавливает его после теста.
@asynccontextmanager
async def worker_process(url, channel, *, fail_rate):
    env = {
        **os.environ,
        "RABBITMQ_URL": url,
        "ECHO_MIN_DELAY": "0.02",
        "ECHO_MAX_DELAY": "0.02",
        "ECHO_FAIL_RATE": str(fail_rate),
        "RABBITMQ_RETRY_DELAY": "0.1",
    }
    process = await asyncio.create_subprocess_exec(
        sys.executable,
        "-m",
        "app.echo_worker",
        env=env,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.STDOUT,
    )
    try:
        # Проверяет подключение отдельного EchoWorker к очереди tasks.echo.
        async def ready():
            if process.returncode is not None:
                output = (await process.communicate())[0].decode(errors="replace")
                raise AssertionError("EchoWorker failed to start: " + output)
            declaration = await channel.get_underlay_channel()
            state = await declaration.queue_declare(queue=ECHO_QUEUE.name, passive=True)
            return state.consumer_count > 0

        await until(ready)
        yield process
    finally:
        if process.returncode is None:
            process.terminate()
        await asyncio.wait_for(process.communicate(), 10)


# Проверяет успешное открытие SSE и возвращает итератор строк HTTP-потока.
async def connected(response):
    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/event-stream")
    iterator = response.aiter_lines()
    assert await anext(iterator) == ": connected"
    assert await anext(iterator) == ""
    return iterator


# Ожидает событие task.updated и извлекает его JSON-данные из SSE.
async def updated(iterator):
    async with asyncio.timeout(5):
        async for line in iterator:
            if line == "event: task.updated":
                data = await anext(iterator)
                return json.loads(data.removeprefix("data: "))
    raise AssertionError("Missing SSE event")


# Проверяет реальный echo-цикл, redelivery и доставку SSE только инициатору.
@pytest.mark.parametrize("fail_rate,status", [(0, "successful"), (1, "failed")])
async def test_full_cycle_real_rabbit_worker_postgres_and_personal_http_sse(
    real_api, rabbit_connection, auth_users, auth_headers, monkeypatch, fail_rate, status
):
    app, client = real_api
    _, channel, url = rabbit_connection
    store = (
        await client.post(
            "/stores",
            json={"address": "Real worker store", "group_id": auth_users["groups"][0]},
            headers=auth_headers("operator.personal"),
        )
    ).json()
    assert (await client.get("/notifications/stream")).status_code == 401
    assert (
        await client.get("/notifications/stream", params={"token": "not-accepted-in-query"})
    ).status_code == 401
    attempts = []
    original = task_results.handle_result

    # Однократно имитирует ошибку БД для проверки настоящей повторной доставки RabbitMQ.
    async def db_error_once(database, hub, message):
        attempts.append(time.monotonic())
        if len(attempts) == 1:
            raise OperationalError("synthetic unavailable DB", {}, Exception("offline"))
        return await original(database, hub, message)

    monkeypatch.setattr(task_results, "handle_result", db_error_once)
    async with (
        client.stream("GET", "/notifications/stream", headers=auth_headers()) as one,
        client.stream("GET", "/notifications/stream", headers=auth_headers()) as two,
        client.stream("GET", "/notifications/stream", headers=auth_headers("user_b")) as other,
    ):
        first = await connected(one)
        second = await connected(two)
        foreign = await connected(other)
        created = await client.post(
            "/stores/tasks", json={"store_id": store["id"]}, headers=auth_headers()
        )
        assert created.status_code == 201, created.text
        task = created.json()
        assert (
            task["status"] == "created"
            and task["created_by_user_id"] == auth_users["users"]["user_a"]
        )
        assert task["dt_published"] is not None
        queue = await channel.declare_queue(ECHO_QUEUE.name, passive=True)
        outgoing = await queue.get(timeout=3)
        assert outgoing.delivery_mode == aio_pika.DeliveryMode.PERSISTENT
        assert json.loads(outgoing.body) == {
            "task_id": task["id"],
            "type": "run",
            "entity_type": "store",
            "entity_id": store["id"],
        }
        await outgoing.nack(requeue=True)
        async with worker_process(url, channel, fail_rate=fail_rate):
            event_one, event_two = await asyncio.gather(updated(first), updated(second))
            assert event_one == event_two == {"task_id": task["id"], "status": status}
            assert len(attempts) >= 2 and attempts[1] - attempts[0] >= 0.08
            current = await client.get(f"/stores/tasks/{task['id']}", headers=auth_headers())
            assert current.json()["status"] == status
            assert current.json()["result"] == (
                {"message": "Echo completed"} if status == "successful" else None
            )
            assert current.json()["error"] == ("Synthetic failure" if status == "failed" else None)
            assert current.json()["dt_lastupdate"] > task["dt_lastupdate"]
            assert (
                await client.get(f"/stores/tasks/{task['id']}", headers=auth_headers("user_b"))
            ).status_code == 404
            # A real duplicate result is consumed and acknowledged, with no second event.
            await publish_result(
                app.state.broker,
                TaskResult(
                    task_id=task["id"], status="successful", result=EchoResult(message="Duplicate")
                ),
                timeout=3,
            )

            # Проверяет, обработал ли subscriber повторное сообщение результата.
            async def duplicate_consumed():
                return len(attempts) >= 3

            await until(duplicate_consumed)
            later = (await client.get(f"/stores/tasks/{task['id']}", headers=auth_headers())).json()
            assert (
                later["status"] == status
                and later["dt_lastupdate"] == current.json()["dt_lastupdate"]
                and later["result"] == current.json()["result"]
                and later["error"] == current.json()["error"]
            )
            assert all(
                queue.empty()
                for queue in app.state.notification_hub.queues[auth_users["users"]["user_a"]]
            )
            # The other user receives keepalive only, even though an admin sees the task.
            assert await anext(foreign) == ": keepalive"
            assert all(
                queue.empty()
                for queue in app.state.notification_hub.queues[auth_users["users"]["user_b"]]
            )

    # Проверяет, удалены ли очереди всех отключённых SSE-клиентов.
    async def disconnected():
        return not app.state.notification_hub.queues

    await until(disconnected)


# Проверяет ответ 503 с сохранённой Task при отключении настоящего брокера.
async def test_real_disconnected_broker_returns_saved_id(real_api, auth_users, auth_headers):
    app, client = real_api
    headers = auth_headers("operator.personal")
    store = (
        await client.post(
            "/stores",
            json={"address": "Broker unavailable", "group_id": auth_users["groups"][0]},
            headers=headers,
        )
    ).json()
    await app.state.broker.stop()
    response = await client.post("/stores/tasks", json={"store_id": store["id"]}, headers=headers)
    assert response.status_code == 503, response.text
    assert "retry_url" not in response.json()
    stored = (
        await client.get(f"/stores/tasks/{response.json()['task_id']}", headers=headers)
    ).json()
    assert (
        stored["status"] == "created" and stored["publish_error"] and stored["dt_published"] is None
    )


# Проверяет, что неверный JSON и неизвестная Task не останавливают consumers.
async def test_invalid_json_and_missing_task_do_not_stall_real_consumers(
    real_api, rabbit_connection, monkeypatch
):
    app, _ = real_api
    _, channel, url = rabbit_connection
    observed = asyncio.Event()
    original = task_results.handle_result

    # Отмечает обработку результата отсутствующей Task без изменений данных.
    async def missing(database, hub, message):
        changed = await original(database, hub, message)
        assert not changed
        observed.set()
        return changed

    monkeypatch.setattr(task_results, "handle_result", missing)
    async with worker_process(url, channel, fail_rate=0):
        for name in (ECHO_QUEUE.name, RESULTS_QUEUE.name):
            await channel.default_exchange.publish(
                aio_pika.Message(
                    body=b"{",
                    content_type="application/json",
                    delivery_mode=aio_pika.DeliveryMode.PERSISTENT,
                ),
                routing_key=name,
            )
        await channel.default_exchange.publish(
            aio_pika.Message(
                body=b'{"task_id":999999,"type":"run","entity_type":"store","entity_id":1}',
                content_type="application/json",
                delivery_mode=aio_pika.DeliveryMode.PERSISTENT,
            ),
            routing_key=ECHO_QUEUE.name,
        )
        await asyncio.wait_for(observed.wait(), 5)
        # Delivery of a subsequent valid message proves poison JSON did not stall
        # either consumer; missing tasks are acknowledged without a DB write.
        observed.clear()
        await publish_result(
            app.state.broker,
            TaskResult(
                task_id=999999, status="successful", result=EchoResult(message="Unknown task")
            ),
            timeout=3,
        )
        await asyncio.wait_for(observed.wait(), 5)
