# Проверяет публикацию задач, результаты, идемпотентность, ошибки и очереди SSE.
import asyncio
from datetime import UTC, datetime
from unittest.mock import AsyncMock

import pytest
from sqlalchemy import func, select
from sqlalchemy.exc import OperationalError

from app.auth.permissions import AccessContext
from app.core.config import EchoWorkerSettings
from app.db.errors import PermissionDenied
from app.db.models import Task
from app.echo_worker import consume_task, echo
from app.notifications.hub import NotificationHub
from app.notifications.sse import event_stream
from app.publishers.tasks import publish_result, publish_task
from app.subscribers.task_results import consume_result
from app.tasks import create, result
from app.validate.task_messages import EchoResult, TaskMessage, TaskResult


# Создаёт корректное сообщение успешного echo-результата для теста.
def successful(task_id):
    return TaskResult(
        task_id=task_id, status="successful", result=EchoResult(message="Echo completed")
    )


# Создаёт тестовое RMQ-сообщение с наблюдаемыми асинхронными подтверждениями.
def message_mock():
    return AsyncMock()


# Проверяет commit до publish и назначение инициатора из авторизации.
async def test_creation_commits_before_publish_and_uses_authenticated_initiator(
    client, seeded, db, app, test_admin, monkeypatch
):
    published = []

    # Проверяет, что Task уже сохранена и DB-соединение освобождено до публикации.
    async def publish(broker, message, *, timeout):
        assert db.engine.pool.checkedout() == 0
        async with db.system_session() as session:
            stored = await session.get(Task, message.task_id)
            assert stored.status == "created" and stored.created_by_user_id == test_admin
            assert stored.result is None and stored.error is None
            assert (
                await session.scalar(
                    select(Task.id).where(
                        Task.id == message.task_id, Task.result.is_(None), Task.error.is_(None)
                    )
                )
                == message.task_id
            )
        published.append(message.model_dump())

    monkeypatch.setattr(create, "publish_task", publish)
    response = await client.post("/stores/tasks", json={"store_id": seeded["stores"][0]})
    assert response.status_code == 201, response.text
    task = response.json()
    assert published == [
        {
            "task_id": task["id"],
            "type": "run",
            "entity_type": "store",
            "entity_id": seeded["stores"][0],
        }
    ]
    assert task["dt_published"] and not task["publish_error"]
    forged = await client.post(
        "/stores/tasks", json={"store_id": seeded["stores"][0], "created_by_user_id": 999}
    )
    assert forged.status_code == 422


# Проверяет диагностику сбоя RabbitMQ и retry без создания второй Task.
async def test_broker_failure_is_diagnostic_and_retry_does_not_duplicate(client, seeded, db, app):
    app.state.broker.failure = True
    failed = await client.post("/stores/tasks", json={"store_id": seeded["stores"][0]})
    assert failed.status_code == 503, failed.text
    id = failed.json()["task_id"]
    stored = (await client.get(f"/stores/tasks/{id}")).json()
    assert (
        stored["status"] == "created" and stored["dt_published"] is None and stored["publish_error"]
    )
    assert stored["result"] is None and stored["error"] is None
    app.state.broker.failure = False
    retry = await client.post(failed.json()["retry_url"])
    assert retry.status_code == 200 and retry.json()["id"] == id
    assert retry.json()["dt_published"] and not retry.json()["publish_error"]
    assert (await client.post(failed.json()["retry_url"])).status_code == 409
    async with db.system_session() as session:
        assert await session.scalar(select(func.count()).select_from(Task)) == 1
    assert len(app.state.broker.messages) == 1


# Проверяет отказ неподдерживаемому типу без Task и публикации.
async def test_unsupported_type_rejected_without_task_or_publication(client, seeded, db, app):
    response = await client.post(
        "/stores/tasks", json={"store_id": seeded["stores"][0], "type": "recalculate"}
    )
    assert response.status_code == 422 and "run" in response.text
    assert not app.state.broker.messages
    async with db.system_session() as session:
        assert await session.scalar(select(func.count()).select_from(Task)) == 0


# Проверяет сохранение результата до SSE и неизменность первого финального итога.
@pytest.mark.parametrize("status", ["successful", "failed"])
async def test_results_commit_then_notify_once_and_keep_final_status(
    client, seeded, db, app, test_admin, status
):
    task = (await client.post("/stores/tasks", json={"store_id": seeded["stores"][0]})).json()
    hub = app.state.notification_hub
    own = hub.subscribe(test_admin)
    second = hub.subscribe(test_admin)
    other = hub.subscribe(test_admin + 999)
    message = (
        successful(task["id"])
        if status == "successful"
        else TaskResult(task_id=task["id"], status="failed", error="Synthetic failure")
    )
    expected_result = {"message": "Echo completed"} if status == "successful" else None
    expected_error = "Synthetic failure" if status == "failed" else None
    assert await result.handle_result(db, hub, message)
    async with db.system_session() as session:
        saved = await session.get(Task, task["id"])
        timestamp = saved.dt_lastupdate
        assert saved.status == status
        assert saved.result == expected_result and saved.error == expected_error
        if expected_result is None:
            assert (
                await session.scalar(
                    select(Task.id).where(Task.id == task["id"], Task.result.is_(None))
                )
                == task["id"]
            )
        assert timestamp > datetime.fromisoformat(task["dt_lastupdate"].replace("Z", "+00:00"))
    persisted = (await client.get(f"/stores/tasks/{task['id']}")).json()
    assert persisted["result"] == expected_result and persisted["error"] == expected_error
    for queue in (own, second):
        assert queue.get_nowait() == {"task_id": task["id"], "status": status}
    assert other.empty()
    conflicting = (
        TaskResult(task_id=task["id"], status="failed", error="Must not overwrite")
        if status == "successful"
        else successful(task["id"])
    )
    assert not await result.handle_result(db, hub, conflicting)
    assert own.empty() and second.empty()
    async with db.system_session() as session:
        saved = await session.get(Task, task["id"])
        assert saved.dt_lastupdate == timestamp
        assert saved.result == expected_result and saved.error == expected_error


# Проверяет, что из конкурентных результатов сохраняется и уведомляется только один.
async def test_concurrent_results_have_one_winner(client, seeded, db, app, test_admin):
    id = (await client.post("/stores/tasks", json={"store_id": seeded["stores"][0]})).json()["id"]
    queue = app.state.notification_hub.subscribe(test_admin)
    messages = [
        TaskResult(task_id=id, status="successful", result=EchoResult(message=f"Winner {i}"))
        for i in range(4)
    ]
    outcomes = await asyncio.gather(
        *(result.handle_result(db, app.state.notification_hub, message) for message in messages)
    )
    assert outcomes.count(True) == 1 and queue.qsize() == 1
    async with db.system_session() as session:
        saved = await session.get(Task, id)
        assert saved.result == messages[outcomes.index(True)].result.model_dump()


# Проверяет неизвестную Task и системную задачу без персонального SSE-адресата.
async def test_missing_task_and_system_task_without_initiator(db, seeded):
    hub = NotificationHub()
    assert not await result.handle_result(db, hub, successful(99999))
    async with db.system_session() as session:
        task = Task(type="run", status="created", group_id=seeded["group_a"])
        session.add(task)
        await session.commit()
        id = task.id
    assert await result.handle_result(db, hub, successful(id))
    assert hub.queues == {}


# Проверяет сохранность результата и ACK при ошибке отправки SSE.
async def test_sse_failure_does_not_undo_commit_or_request_redelivery(
    client, seeded, db, app, monkeypatch
):
    id = (await client.post("/stores/tasks", json={"store_id": seeded["stores"][0]})).json()["id"]

    # Имитирует ошибку доставки уведомления после сохранения результата.
    def fail(*args):
        raise RuntimeError("Synthetic notification failure")

    monkeypatch.setattr(app.state.notification_hub, "publish", fail)
    delivery = message_mock()
    await consume_result(successful(id).model_dump(), delivery, db, app.state.notification_hub, 0.1)
    delivery.ack.assert_awaited_once()
    delivery.nack.assert_not_awaited()
    async with db.system_session() as session:
        saved = await session.get(Task, id)
        assert (
            saved.status == "successful"
            and saved.result == {"message": "Echo completed"}
            and saved.error is None
        )
    persisted = (await client.get(f"/stores/tasks/{id}")).json()
    assert persisted["result"] == {"message": "Echo completed"} and persisted["error"] is None


# Проверяет задержку перед NACK и отсутствие ACK при ошибке сохранения в БД.
async def test_db_failure_delays_nack_without_ack(monkeypatch):
    order = []

    # Имитирует недоступность БД при обработке результата задачи.
    async def fail(*args):
        raise OperationalError("synthetic", {}, Exception("Database unavailable"))

    # Запоминает задержку повтора, не ожидая реальное время.
    async def sleep(delay):
        order.append(("delay", delay))

    delivery = message_mock()
    delivery.nack.side_effect = lambda **kwargs: order.append(("nack", kwargs))
    monkeypatch.setattr("app.subscribers.task_results.handle_result", fail)
    monkeypatch.setattr("app.subscribers.task_results.asyncio.sleep", sleep)
    await consume_result(successful(1).model_dump(), delivery, None, None, 2)
    assert order == [("delay", 2), ("nack", {"requeue": True})]
    delivery.ack.assert_not_awaited()


# Проверяет управляемый исход EchoWorker и ACK после confirm результата.
@pytest.mark.parametrize("fail_rate,status", [(0, "successful"), (1, "failed")])
async def test_echo_deterministic_modes_and_ack_after_result_confirmation(
    monkeypatch, fail_rate, status
):
    settings = EchoWorkerSettings(
        echo_min_delay=0, echo_max_delay=0, echo_fail_rate=fail_rate, _env_file=None
    )
    task = TaskMessage(task_id=1, type="run", entity_type="store", entity_id=1)
    assert (await echo(task, settings)).status == status
    order = []

    # Запоминает confirm результата для проверки, что ACK выполняется позже.
    async def publish(broker, message, *, timeout):
        assert message.status == status
        order.append("confirmed")

    delivery = message_mock()
    delivery.ack.side_effect = lambda: order.append("acked")
    monkeypatch.setattr("app.echo_worker.publish_result", publish)
    await consume_task(task.model_dump(), delivery, object(), settings)
    assert order == ["confirmed", "acked"]


# Проверяет NACK при сбое публикации echo-результата и reject неверных сообщений.
async def test_echo_result_publish_failure_nacks_and_invalid_messages_are_rejected(monkeypatch):
    settings = EchoWorkerSettings(
        echo_min_delay=0, echo_max_delay=0, rabbitmq_retry_delay=0.1, _env_file=None
    )
    monkeypatch.setattr("app.echo_worker.publish_result", AsyncMock(side_effect=ConnectionError()))
    delivery = message_mock()
    await consume_task(
        {"task_id": 1, "type": "run", "entity_type": "store", "entity_id": 1},
        delivery,
        None,
        settings,
    )
    delivery.ack.assert_not_awaited()
    delivery.nack.assert_awaited_once_with(requeue=True)
    invalid = message_mock()
    await consume_task({"task_id": 1, "type": "unknown"}, invalid, None, settings)
    invalid.reject.assert_awaited_once_with(requeue=False)
    invalid_result = message_mock()
    await consume_result({"task_id": 1, "status": "created"}, invalid_result, None, None, 0.1)
    invalid_result.reject.assert_awaited_once_with(requeue=False)


# Проверяет размер очереди, keepalive, отключение клиента и закрытие hub.
async def test_hub_queue_limits_disconnect_keepalive_and_shutdown():
    hub = NotificationHub(queue_size=1)

    class Request:
        disconnected = False

        # Возвращает управляемый признак отключения тестового SSE-клиента.
        async def is_disconnected(self):
            return self.disconnected

    request = Request()
    stream = event_stream(
        request, hub, 1, keepalive=0.01, expires_at=datetime.now(UTC).timestamp() + 60
    )
    assert await anext(stream) == ": connected\n\n"
    assert await anext(stream) == ": keepalive\n\n"
    for id in range(10):
        hub.publish(1, {"task_id": id, "status": "successful"})
    assert '"task_id":9' in await anext(stream)
    await stream.aclose()
    assert not hub.queues
    again = event_stream(
        Request(), hub, 1, keepalive=0.01, expires_at=datetime.now(UTC).timestamp() + 60
    )
    await anext(again)
    pending = asyncio.create_task(anext(again))
    hub.close()
    with pytest.raises(StopAsyncIteration):
        await pending
    assert not hub.queues


# Проверяет права на retry и единственную публикацию при параллельных запросах.
async def test_retry_permissions_and_parallel_retry_use_one_publication(
    raw_client, auth_users, auth_headers, app
):
    group_id = auth_users["groups"][0]
    store = (
        await raw_client.post(
            "/stores",
            json={"address": "Private retry", "group_id": group_id},
            headers=auth_headers("operator.personal"),
        )
    ).json()
    app.state.broker.failure = True
    failed = await raw_client.post(
        "/stores/tasks", json={"store_id": store["id"]}, headers=auth_headers()
    )
    assert failed.status_code == 503
    url = failed.json()["retry_url"]
    assert (await raw_client.post(url, headers=auth_headers("user_ab"))).status_code == 403
    assert (await raw_client.post(url, headers=auth_headers("user_b"))).status_code == 404
    app.state.broker.failure = False
    responses = await asyncio.gather(
        *(raw_client.post(url, headers=auth_headers()) for _ in range(2))
    )
    assert sorted(response.status_code for response in responses) == [200, 409]
    assert len(app.state.broker.messages) == 1


# Проверяет возврат существующего task_id при ошибке записи диагностики доставки.
async def test_delivery_record_db_error_still_returns_existing_task_id(
    client, seeded, db, app, monkeypatch
):
    # Имитирует сбой БД при сохранении диагностики публикации.
    async def fail(*args, **kwargs):
        raise OperationalError("synthetic", {}, Exception("Database unavailable"))

    monkeypatch.setattr(app.state.task_dispatcher, "_record", fail)
    response = await client.post("/stores/tasks", json={"store_id": seeded["stores"][0]})
    assert response.status_code == 503 and response.json()["task_id"] > 0
    assert len(app.state.broker.messages) == 1
    async with db.system_session() as session:
        assert (await session.get(Task, response.json()["task_id"])).status == "created"


# Проверяет общий таймаут publish, включая ожидание восстановления соединения.
@pytest.mark.parametrize("result_message", [False, True])
async def test_publish_timeout_bounds_waiting_for_reconnection(result_message):
    class ReconnectingBroker:
        # Имитирует зависшее восстановление RabbitMQ для проверки таймаута публикации.
        async def publish(self, *args, **kwargs):
            await asyncio.Event().wait()

    message = (
        successful(1)
        if result_message
        else TaskMessage(task_id=1, type="run", entity_type="store", entity_id=1)
    )
    publisher = publish_result if result_message else publish_task
    with pytest.raises(TimeoutError):
        async with asyncio.timeout(1):
            await publisher(ReconnectingBroker(), message, timeout=0.01)


# Проверяет запрет изменения result/error задачи через обычную request-сессию.
@pytest.mark.parametrize("field,value", [("result", {"message": "forged"}), ("error", "forged")])
async def test_result_fields_cannot_be_changed_in_request_session(
    client, seeded, db, test_admin, field, value
):
    id = (await client.post("/stores/tasks", json={"store_id": seeded["stores"][0]})).json()["id"]
    async with db.session(AccessContext(test_admin, frozenset(), True)) as session:
        task = await session.get(Task, id)
        setattr(task, field, value)
        with pytest.raises(PermissionDenied):
            await session.commit()
    async with db.system_session() as session:
        task = await session.get(Task, id)
        assert task.status == "created" and task.result is None and task.error is None
