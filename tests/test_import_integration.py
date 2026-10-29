# Проверяет полный CSV-цикл с отдельным ImportWorker, RabbitMQ, PostgreSQL и SSE.
import asyncio
import json
import os
import sys
from contextlib import asynccontextmanager

import aio_pika
import pytest
from sqlalchemy import func, select
from test_rabbit_integration import connected, until, updated
from test_rabbit_integration import rabbit_connection as rabbit_connection
from test_rabbit_integration import real_api as real_api

from app.core.broker import IMPORT_QUEUE
from app.db.models import Product
from app.publishers.tasks import publish_import
from app.subscribers import task_results
from app.validate.task_messages import ImportTaskMessage

pytestmark = pytest.mark.integration


# Запускает отдельный ImportWorker для изолированной тестовой схемы и останавливает его.
@asynccontextmanager
async def import_worker_process(app, db, url, channel):
    schema = db.engine.get_execution_options()["schema_translate_map"][None]
    env = {
        **os.environ,
        "DATABASE_URL": os.environ["TEST_DATABASE_URL"],
        "DATABASE_SCHEMA": schema,
        "RABBITMQ_URL": url,
        "UPLOAD_DIR": str(app.state.settings.upload_dir.resolve()),
        "IMPORT_BATCH_SIZE": "200",
        "RABBITMQ_RETRY_DELAY": "0.1",
    }
    process = await asyncio.create_subprocess_exec(
        sys.executable,
        "-m",
        "app.import_worker",
        env=env,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.STDOUT,
    )
    try:
        # Проверяет, подключился ли отдельный ImportWorker к очереди tasks.import.
        async def ready():
            if process.returncode is not None:
                raise AssertionError((await process.communicate())[0].decode(errors="replace"))
            state = await (await channel.get_underlay_channel()).queue_declare(
                queue=IMPORT_QUEUE.name, passive=True
            )
            return state.consumer_count > 0

        await until(ready)
        yield process
    finally:
        if process.returncode is None:
            process.terminate()
        await asyncio.wait_for(process.communicate(), 10)


# Проверяет полный CSV-цикл с реальным worker, БД, RabbitMQ и персональным SSE.
@pytest.mark.parametrize("invalid", [False, True])
async def test_csv_upload_real_import_worker_db_result_and_personal_sse(
    real_api, rabbit_connection, db, auth_users, auth_headers, monkeypatch, invalid
):
    app, client = real_api
    _, channel, url = rabbit_connection
    headers = auth_headers("operator.personal")
    group = auth_users["groups"][0]
    rows = 350 if invalid else 1207
    csv = "name,group_id\n" + "".join(f"CSV product {i},{group}\n" for i in range(rows))
    if invalid:
        csv += "Broken,not-an-id\n"
    async with (
        client.stream("GET", "/notifications/stream", headers=headers) as response,
        client.stream("GET", "/notifications/stream", headers=auth_headers()) as other,
    ):
        stream = await connected(response)
        foreign = await connected(other)
        uploaded = await client.post(
            "/import",
            data={"type": "products", "group_id": group},
            files={"file": ("products.csv", csv.encode(), "text/csv")},
            headers=headers,
        )
        assert uploaded.status_code == 201, uploaded.text
        accepted = uploaded.json()
        assert accepted["status"] == "created"
        wire_queue = await channel.declare_queue(IMPORT_QUEUE.name, passive=True)
        outgoing = await wire_queue.get(timeout=3)
        expected = {
            "task_id": accepted["task_id"],
            "import_source_id": accepted["import_source_id"],
            "type": "import_products",
        }
        assert json.loads(outgoing.body) == expected
        assert outgoing.delivery_mode == aio_pika.DeliveryMode.PERSISTENT
        await outgoing.nack(requeue=True)
        async with import_worker_process(app, db, url, channel):
            event = await updated(stream)
            assert event == {
                "task_id": accepted["task_id"],
                "status": "failed" if invalid else "successful",
            }
            saved = (
                await client.get(f"/import/{accepted['import_source_id']}", headers=headers)
            ).json()
            async with db.system_session() as session:
                count = await session.scalar(select(func.count()).select_from(Product))
            if invalid:
                assert count == 0 and saved["row_count"] == 0 and saved["imported_at"] is None
                assert saved["task"]["result"] is None
                assert saved["task"]["error"] == "CSV row 352: invalid group_id"
            else:
                assert (
                    count == rows
                    and saved["row_count"] == rows
                    and saved["imported_at"] is not None
                )
                assert saved["task"]["result"] == {
                    "import_source_id": saved["id"],
                    "imported_rows": rows,
                }
                assert saved["task"]["error"] is None
                replayed = asyncio.Event()
                original = task_results.handle_result

                # Проверяет неизменность задачи после повторного результата импортированного CSV.
                async def replay(database, hub, message):
                    changed = await original(database, hub, message)
                    assert not changed
                    replayed.set()
                    return changed

                monkeypatch.setattr(task_results, "handle_result", replay)
                await publish_import(
                    app.state.broker, ImportTaskMessage.model_validate(expected), timeout=3
                )
                await asyncio.wait_for(replayed.wait(), 5)
                later = (await client.get(f"/import/{saved['id']}", headers=headers)).json()
                assert later == saved
                async with db.system_session() as session:
                    assert await session.scalar(select(func.count()).select_from(Product)) == rows
            assert (app.state.settings.upload_dir / saved["filename"]).exists()
            assert await anext(foreign) == ": keepalive"
            assert (await client.get("/import", headers=auth_headers())).status_code == 403
