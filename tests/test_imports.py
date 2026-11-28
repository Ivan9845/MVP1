# Проверяет CSV-импорт на PostgreSQL: порции, ошибки, rollback, повторы и права.
import asyncio
import os
from unittest.mock import AsyncMock

import pytest
from sqlalchemy import event, func, select
from sqlalchemy.exc import OperationalError

from app.core.config import ImportWorkerSettings
from app.db.models import ImportSource, Product, Task
from app.import_worker import consume_import
from app.imports.csv_reader import CsvImportError
from app.imports.products import import_products
from app.tasks.result import handle_result
from app.validate.task_messages import ImportTaskMessage, TaskResult


# Создаёт настройки ImportWorker отдельно от API, сохраняя общий каталог CSV.
@pytest.fixture
def import_settings(app):
    return ImportWorkerSettings(
        database_url=os.environ["TEST_DATABASE_URL"],
        environment="test",
        upload_dir=app.state.settings.upload_dir,
        _env_file=None,
    )


# Загружает тестовый CSV через API и возвращает сообщение созданного import-задания.
async def upload(client, seeded, body):
    response = await client.post(
        "/import",
        data={"type": "products", "group_id": seeded["group_a"]},
        files={"file": ("products.csv", body, "text/csv")},
    )
    assert response.status_code == 201, response.text
    data = response.json()
    return ImportTaskMessage(task_id=data["task_id"], import_source_id=data["import_source_id"])


# Создаёт тестовое RMQ-сообщение с наблюдаемыми ACK/NACK.
def delivery():
    return AsyncMock()


# Считает Products в отдельной тестовой схеме PostgreSQL.
async def count_products(db):
    async with db.system_session() as session:
        return await session.scalar(select(func.count()).select_from(Product))


# Проверяет создание источника и личной задачи, а также публикацию только ID.
async def test_import_upload_creates_owned_task_and_publishes_identifiers_only(
    client, seeded, db, app, test_admin
):
    msg = await upload(client, seeded, b"name,group_id\nCoffee,1\n")
    body, queue, options = app.state.broker.messages[0]
    assert queue.name == "tasks.import" and options["persist"] and options["mandatory"]
    assert body == msg.model_dump() and set(body) == {"task_id", "import_source_id", "type"}
    async with db.system_session() as session:
        source = await session.get(ImportSource, msg.import_source_id)
        task = await session.get(Task, msg.task_id)
        assert source.type == "products" and source.task_id == task.id
        assert source.row_count == 0 and source.imported_at is None
        assert task.type == "import_products" and task.created_by_user_id == test_admin
        assert task.group_id == seeded["group_a"] and task.status == "created"
        assert (
            app.state.settings.upload_dir / source.filename
        ).read_bytes() == b"name,group_id\nCoffee,1\n"
    assert await count_products(db) == 0  # API never parses/inserts CSV rows.


# Проверяет bulk-вставку 2505 Products порциями с одним commit на файл.
async def test_import_batches_use_one_transaction_and_bulk_inserts(
    client, seeded, db, app, test_admin, import_settings
):
    body = "name,group_id\n" + "".join(f"Product {i},{seeded['group_a']}\n" for i in range(2505))
    msg = await upload(client, seeded, body.encode())
    inserts, commits = [], []

    # Запоминает INSERT Products, чтобы проверить размер и число bulk-порций.
    def statement(conn, cursor, sql, params, context, executemany):
        if sql.startswith("INSERT INTO") and ".products " in sql:
            inserts.append(sql)

    # Считает commit, чтобы проверить единственную транзакцию на весь CSV.
    def committed(conn):
        commits.append(1)

    event.listen(db.engine.sync_engine, "before_cursor_execute", statement)
    event.listen(db.engine.sync_engine, "commit", committed)
    try:
        result = await import_products(db, msg, import_settings)
    finally:
        event.remove(db.engine.sync_engine, "before_cursor_execute", statement)
        event.remove(db.engine.sync_engine, "commit", committed)
    assert len(inserts) == 3 and len(commits) == 1
    assert result.result.imported_rows == 2505 and await count_products(db) == 2505
    async with db.system_session() as session:
        source = await session.get(ImportSource, msg.import_source_id)
        assert source.row_count == 2505 and source.imported_at is not None
        assert (await session.get(Task, msg.task_id)).status == "created"
    queue = app.state.notification_hub.subscribe(test_admin)
    assert await handle_result(db, app.state.notification_hub, result)
    assert queue.get_nowait() == {"task_id": msg.task_id, "status": "successful"}
    saved = (await client.get(f"/import/{msg.import_source_id}")).json()
    assert saved["task"]["result"] == {
        "import_source_id": msg.import_source_id,
        "imported_rows": 2505,
    }


# Проверяет BOM, кавычки, пустые строки, nullable-селектор и разные группы CSV.
async def test_utf8_bom_quoted_names_blank_rows_optional_selector_and_mixed_groups(
    client, seeded, db, app, import_settings
):
    body = f'name,group_id,store_selector_id\r\n"Caf\u00e9, dark",{seeded["group_a"]},{seeded["selectors"][0]}\r\n\r\nTea,{seeded["group_b"]},\r\n,,\r\n'
    msg = await upload(client, seeded, b"\xef\xbb\xbf" + body.encode())
    result = await import_products(db, msg, import_settings)
    assert result.result.imported_rows == 2
    async with db.system_session() as session:
        products = list(await session.scalars(select(Product).order_by(Product.id)))
        assert [p.name for p in products] == ["Caf\u00e9, dark", "Tea"]
        assert products[1].store_selector_id is None and products[1].group_id == seeded["group_b"]


# Проверяет отказ для неверного CSV с номером строки и без вставленных Products.
@pytest.mark.parametrize(
    "body,error",
    [
        (b"\xef\xbb\xbf", "row 1: empty"),
        (b"name,group_id\n", "no product rows"),
        (b"name\nCoffee\n", "required unique headers"),
        (b"name,group_id,group_id\nCoffee,1,1\n", "required unique headers"),
        (b"name,group_id,unknown\nCoffee,1,x\n", "unsupported columns"),
        (b"name,group_id\nCoffee,nope\n", "row 2: invalid group_id"),
        (b"name,group_id\nCoffee,2147483648\n", "row 2: invalid group_id"),
        (b"name,group_id\n,1\n", "row 2: name"),
        (b"name,group_id\nCoffee,999999\n", "row 2: group_id does not exist"),
        (
            b"name,group_id,store_selector_id\nCoffee,1,999999\n",
            "row 2: store_selector_id does not exist",
        ),
        (b"name,group_id\n\xff,1\n", "row 2: invalid UTF-8"),
        (b'name,group_id\n"unterminated,1\n', "row 2: invalid CSV syntax"),
        (b"name,group_id\n" + b"x" * 5000 + b",1\n", "row 2: physical line"),
    ],
)
async def test_invalid_csv_fails_with_safe_row_diagnostic_and_no_inserts(
    client, seeded, db, app, body, error, import_settings
):
    msg = await upload(client, seeded, body)
    wire = delivery()
    await consume_import(msg.model_dump(), wire, app.state.broker, db, import_settings)
    wire.ack.assert_awaited_once()
    wire.nack.assert_not_awaited()
    result = TaskResult.model_validate(app.state.broker.messages[-1][0])
    assert result.status == "failed" and error in result.error
    assert await count_products(db) == 0
    await handle_result(db, app.state.notification_hub, result)
    source = (await client.get(f"/import/{msg.import_source_id}")).json()
    assert source["row_count"] == 0 and source["imported_at"] is None
    assert source["task"]["error"] == result.error and source["task"]["status"] == "failed"
    assert str(app.state.settings.upload_dir) not in result.error


# Проверяет полный rollback при ошибке после уже вставленной порции CSV.
async def test_error_after_successful_batches_rolls_back_entire_file(
    client, seeded, db, app, import_settings
):
    import_settings.import_batch_size = 2
    body = f"name,group_id\nOne,{seeded['group_a']}\nTwo,{seeded['group_a']}\nThree,{seeded['group_a']}\nBroken,not-an-id\n".encode()
    msg = await upload(client, seeded, body)
    with pytest.raises(CsvImportError, match="CSV row 5: invalid group_id"):
        await import_products(db, msg, import_settings)
    assert await count_products(db) == 0
    async with db.system_session() as session:
        source = await session.get(ImportSource, msg.import_source_id)
        assert source.imported_at is None and source.row_count == 0


# Проверяет единственную вставку при конкурентных попытках и повторах одного импорта.
async def test_two_concurrent_imports_and_replays_insert_once(
    client, seeded, db, app, import_settings
):
    msg = await upload(client, seeded, f"name,group_id\nCoffee,{seeded['group_a']}\n".encode())
    outcomes = await asyncio.gather(*(import_products(db, msg, import_settings) for _ in range(2)))
    assert outcomes[0] == outcomes[1] and await count_products(db) == 1
    first = (await client.get(f"/import/{msg.import_source_id}")).json()
    assert await import_products(db, msg, import_settings) == outcomes[0]
    assert (await client.get(f"/import/{msg.import_source_id}")).json()["imported_at"] == first[
        "imported_at"
    ]
    assert await count_products(db) == 1


# Проверяет повтор после сбоя публикации результата без дублирования Products.
async def test_result_publish_failure_after_commit_replays_without_duplicate_products(
    client, seeded, db, app, import_settings
):
    msg = await upload(client, seeded, f"name,group_id\nCoffee,{seeded['group_a']}\n".encode())
    app.state.broker.failure = True
    first = delivery()
    await consume_import(msg.model_dump(), first, app.state.broker, db, import_settings)
    first.nack.assert_awaited_once_with(requeue=True)
    first.ack.assert_not_awaited()
    assert await count_products(db) == 1
    app.state.broker.failure = False
    second = delivery()
    await consume_import(msg.model_dump(), second, app.state.broker, db, import_settings)
    second.ack.assert_awaited_once()
    assert await count_products(db) == 1
    await handle_result(
        db, app.state.notification_hub, TaskResult.model_validate(app.state.broker.messages[-1][0])
    )
    assert (await client.get(f"/import/{msg.import_source_id}")).json()["task"][
        "status"
    ] == "successful"


# Проверяет сохранность источника и файла при сбое публикации и новую задачу при перезагрузке CSV.
async def test_failed_initial_publish_keeps_source_and_file(client, seeded, db, app):
    body = f"name,group_id\nCoffee,{seeded['group_a']}\n".encode()
    app.state.broker.failure = True
    response = await client.post(
        "/import",
        data={"type": "products", "group_id": seeded["group_a"]},
        files={"file": ("products.csv", body, "text/csv")},
    )
    assert response.status_code == 503, response.text
    assert "retry_url" not in response.json()
    source_id = response.json()["import_source_id"]
    source = (await client.get(f"/import/{source_id}")).json()
    assert source["task"]["id"] == response.json()["task_id"]
    assert source["task"]["publish_error"] and source["task"]["dt_published"] is None
    assert (app.state.settings.upload_dir / source["filename"]).read_bytes() == body
    app.state.broker.failure = False
    new_import = await upload(client, seeded, body)
    assert new_import.task_id != response.json()["task_id"]
    assert new_import.import_source_id != source_id
    async with db.system_session() as session:
        assert await session.scalar(select(func.count()).select_from(Task)) == 2
        assert await session.scalar(select(func.count()).select_from(ImportSource)) == 2


# Проверяет публикацию failed без повтора работы и без секретов в диагностике.
async def test_technical_failure_is_final_and_sanitized(
    client, seeded, db, app, monkeypatch, caplog, import_settings
):
    msg = await upload(client, seeded, b"name,group_id\nCoffee,1\n")
    failure = AsyncMock(side_effect=OperationalError("secret SQL", {}, Exception("secret URL")))
    monkeypatch.setattr("app.import_worker.import_products", failure)
    wire = delivery()
    await consume_import(msg.model_dump(), wire, app.state.broker, db, import_settings)

    failure.assert_awaited_once()
    wire.ack.assert_awaited_once()
    wire.nack.assert_not_awaited()
    assert [queue.name for _, queue, _ in app.state.broker.messages] == [
        "tasks.import",
        "tasks.results",
    ]
    outcome = TaskResult.model_validate(app.state.broker.messages[-1][0])
    assert outcome.status == "failed" and outcome.error == "Import could not complete"
    assert "secret URL" not in caplog.text and "secret SQL" not in outcome.error


# Проверяет глобальный конфликт имён и rollback ранее вставленных порций файла.
@pytest.mark.parametrize("existing_product", [False, True])
async def test_duplicate_product_name_rolls_back_import(
    client, seeded, db, app, import_settings, existing_product
):
    group_a, group_b = seeded["group_a"], seeded["group_b"]
    if existing_product:
        previous = await upload(client, seeded, f"name,group_id\nCoffee,{group_a}\n".encode())
        await import_products(db, previous, import_settings)
    first_name = "Tea" if existing_product else "Coffee"
    body = f"name,group_id\n{first_name},{group_a}\nCoffee,{group_b}\n"
    msg = await upload(client, seeded, body.encode())
    import_settings.import_batch_size = 1
    wire = delivery()
    await consume_import(msg.model_dump(), wire, app.state.broker, db, import_settings)

    wire.ack.assert_awaited_once()
    outcome = TaskResult.model_validate(app.state.broker.messages[-1][0])
    assert outcome.status == "failed" and "duplicate product name" in outcome.error
    async with db.system_session() as session:
        source = await session.get(ImportSource, msg.import_source_id)
        assert source.imported_at is None and source.row_count == 0
        assert list(await session.scalars(select(Product.name))) == (
            ["Coffee"] if existing_product else []
        )


# Проверяет приоритет подтверждённого импорта при неоднозначном техническом сбое.
async def test_persisted_marker_wins_over_ambiguous_technical_failure(
    client, seeded, db, app, import_settings
):
    msg = await upload(client, seeded, f"name,group_id\nCoffee,{seeded['group_a']}\n".encode())
    await import_products(db, msg, import_settings)
    await handle_result(
        db,
        app.state.notification_hub,
        TaskResult(
            task_id=msg.task_id,
            status="failed",
            error="Import could not complete",
        ),
    )
    source = (await client.get(f"/import/{msg.import_source_id}")).json()
    assert source["task"]["status"] == "successful" and source["task"]["error"] is None
    assert source["task"]["result"]["imported_rows"] == 1 and await count_products(db) == 1


# Проверяет отказ опасному пути файла и несоответствию ID источника и задачи.
async def test_path_traversal_and_mismatched_source_are_rejected(
    client, seeded, db, app, import_settings
):
    msg = await upload(client, seeded, b"name,group_id\nCoffee,1\n")
    async with db.system_session() as session:
        source = await session.get(ImportSource, msg.import_source_id)
        source.filename = "../private.csv"
        await session.commit()
    wire = delivery()
    await consume_import(msg.model_dump(), wire, app.state.broker, db, import_settings)
    outcome = TaskResult.model_validate(app.state.broker.messages[-1][0])
    assert outcome.status == "failed" and "Unsafe stored CSV filename" in outcome.error
    mismatched = delivery()
    await consume_import(
        ImportTaskMessage(task_id=msg.task_id, import_source_id=999999).model_dump(),
        mismatched,
        app.state.broker,
        db,
        import_settings,
    )
    mismatched.reject.assert_awaited_once_with(requeue=False)
    assert await count_products(db) == 0


# Проверяет auth, тип импорта, группу и потоковое ограничение размера загрузки.
async def test_upload_auth_unknown_type_missing_group_and_stream_size_limit(
    raw_client, client, auth_users, auth_headers, seeded, db, app
):
    body = {"type": "products", "group_id": seeded["group_a"]}
    file = {"file": ("products.csv", b"name,group_id\nCoffee,1\n", "text/csv")}
    assert (await raw_client.post("/import", data=body, files=file)).status_code == 401
    assert (
        await raw_client.post("/import", data=body, files=file, headers=auth_headers())
    ).status_code == 403
    assert (
        await client.post("/import", data={**body, "type": "sales"}, files=file)
    ).status_code == 422
    assert (
        await client.post("/import", data={**body, "group_id": 999999}, files=file)
    ).status_code == 404
    app.state.settings.import_max_file_size_mb = 1
    response = await client.post(
        "/import", data=body, files={"file": ("large.csv", b"x" * (1024 * 1024 + 1), "text/csv")}
    )
    assert response.status_code == 413
    assert (await client.get("/import")).json()["total"] == 0
    assert not app.state.settings.upload_dir.exists() or not list(
        app.state.settings.upload_dir.iterdir()
    )
