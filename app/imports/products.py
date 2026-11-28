# Импортирует Products одной транзакцией и защищает источник от повторной обработки.
import asyncio
from datetime import UTC, datetime

from asyncpg.exceptions import UniqueViolationError
from sqlalchemy import insert, select
from sqlalchemy.exc import IntegrityError

from app.db.models import Group, ImportSource, Product, StoreSelector, Task
from app.imports.csv_reader import CsvImportError, product_batches
from app.validate.task_messages import ImportProductsResult, TaskResult


class InvalidImportMessage(ValueError):
    pass


# Читает следующую порцию в рабочем потоке и корректно обрабатывает отмену.
async def _next_batch(iterator):
    pending = asyncio.create_task(asyncio.to_thread(next, iterator, None))
    try:
        return await asyncio.shield(pending)
    except asyncio.CancelledError:
        # Do not close a generator while its file read is still running in a thread.
        await asyncio.gather(pending, return_exceptions=True)
        raise


# Проверяет группы и селекторы порции и защищает их от удаления до commit.
async def _validate_foreign_keys(session, batch):
    groups = {row.values["group_id"] for row in batch}
    selectors = {
        row.values["store_selector_id"]
        for row in batch
        if row.values["store_selector_id"] is not None
    }
    known_groups = set(
        await session.scalars(
            select(Group.id).where(Group.id.in_(groups)).with_for_update(read=True, key_share=True)
        )
    )
    known_selectors = (
        set(
            await session.scalars(
                select(StoreSelector.id)
                .where(StoreSelector.id.in_(selectors))
                .with_for_update(read=True, key_share=True)
            )
        )
        if selectors
        else set()
    )
    for row in batch:
        if row.values["group_id"] not in known_groups:
            raise CsvImportError(f"CSV row {row.number}: group_id does not exist")
        selector_id = row.values["store_selector_id"]
        if selector_id is not None and selector_id not in known_selectors:
            raise CsvImportError(f"CSV row {row.number}: store_selector_id does not exist")


# Импортирует CSV одной транзакцией или возвращает итог уже обработанного источника.
async def import_products(database, message, settings) -> TaskResult:
    async with database.system_session() as session:
        source = await session.scalar(
            select(ImportSource)
            .where(ImportSource.id == message.import_source_id)
            .with_for_update()
        )
        if source is None or source.task_id != message.task_id or source.type != "products":
            raise InvalidImportMessage("Import source/task mismatch")
        task = await session.get(Task, message.task_id)
        if task is None or task.type != "import_products":
            raise InvalidImportMessage("Unsupported import task")
        if source.imported_at is not None:
            return TaskResult(
                task_id=task.id,
                status="successful",
                result=ImportProductsResult(
                    import_source_id=source.id, imported_rows=source.row_count
                ),
            )
        if task.status == "failed":
            return TaskResult(
                task_id=task.id, status="failed", error=task.error or "Import task already failed"
            )
        if task.status != "created":
            raise InvalidImportMessage("Import task is already completed without an import marker")
        batches = product_batches(
            settings.upload_dir,
            source.filename,
            batch_size=settings.import_batch_size,
            max_bytes=int(settings.import_max_file_size_mb * 1024 * 1024),
        )
        count = 0
        try:
            while (batch := await _next_batch(batches)) is not None:
                await _validate_foreign_keys(session, batch)
                try:
                    await session.execute(
                        insert(Product).execution_options(render_nulls=True),
                        [row.values for row in batch],
                    )
                except IntegrityError as exc:
                    cause = exc.orig.__cause__
                    if isinstance(cause, UniqueViolationError) and (
                        cause.constraint_name == "uq_products_name"
                    ):
                        raise CsvImportError(
                            f"CSV batch starting at row {batch[0].number}: duplicate product name"
                        ) from exc
                    raise
                count += len(batch)
        finally:
            batches.close()
        source.row_count = count
        source.imported_at = datetime.now(UTC)
        await session.commit()
        return TaskResult(
            task_id=task.id,
            status="successful",
            result=ImportProductsResult(import_source_id=source.id, imported_rows=count),
        )
