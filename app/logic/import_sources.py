# Сохраняет загрузку CSV, создаёт источник и задачу, предоставляет просмотр и retry.
import asyncio
from pathlib import Path
from uuid import uuid4

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from app.db.errors import InvalidInput, NotFound, UploadTooLarge
from app.db.models import ImportSource
from app.tasks.create import new_import_task
from app.validate.import_sources import ImportAccepted, ImportSourcePage, ImportSourceRead


# Возвращает страницу источников импорта с состоянием связанных задач.
async def list_sources(session: AsyncSession, *, page_number: int, page_size: int):
    total = await session.scalar(select(func.count()).select_from(ImportSource))
    rows = (
        await session.scalars(
            select(ImportSource)
            .options(selectinload(ImportSource.task))
            .order_by(ImportSource.id)
            .offset((page_number - 1) * page_size)
            .limit(page_size)
        )
    ).all()
    return ImportSourcePage(
        items=[ImportSourceRead.model_validate(row) for row in rows],
        page_number=page_number,
        page_size=page_size,
        total=total,
    )


# Находит источник импорта по ID и возвращает его вместе с задачей.
async def get_source(session, id: int):
    source = await session.scalar(
        select(ImportSource).where(ImportSource.id == id).options(selectinload(ImportSource.task))
    )
    if source is None:
        raise NotFound("Import source not found")
    return ImportSourceRead.model_validate(source)


# Повторно отправляет импорт существующего источника без создания новой задачи.
async def retry_source(session, id: int, dispatcher):
    task = await dispatcher.send_import(session, id)
    return ImportAccepted(task_id=task.id, import_source_id=id, status=task.status)


# Сохраняет CSV, атомарно создаёт источник с задачей и публикует её после commit.
async def upload_source(
    session,
    filename,
    chunks,
    *,
    type: str,
    group_id: int,
    upload_dir: Path,
    max_bytes: int,
    dispatcher,
):
    if type != "products":
        raise InvalidInput("Only products import is supported")
    if (
        not filename
        or "/" in filename
        or "\\" in filename
        or "\x00" in filename
        or Path(filename).suffix.lower() != ".csv"
    ):
        raise InvalidInput("Supply a CSV filename without a path")
    task = await new_import_task(session, group_id)
    directory = upload_dir.resolve()
    directory.mkdir(parents=True, exist_ok=True)
    stored_name = uuid4().hex + ".csv"
    target = directory / stored_name
    created = False
    committed = False
    try:
        with target.open("xb") as output:
            created = True
            size = 0
            async for chunk in chunks:
                size += len(chunk)
                if size > max_bytes:
                    raise UploadTooLarge(f"CSV file exceeds {max_bytes} bytes")
                output.write(chunk)
        if size == 0:
            raise InvalidInput("CSV files cannot be empty")
        source = ImportSource(filename=stored_name, type=type, task=task, row_count=0)
        session.add(source)

        # Завершает commit и отмечает, что сохранённый файл уже нельзя удалять при ошибке.
        async def finish_commit():
            nonlocal committed
            await session.commit()
            committed = True

        pending = asyncio.create_task(finish_commit())
        try:
            await asyncio.shield(pending)
        except asyncio.CancelledError:
            # Resolve commit outcome before deciding whether the file is orphaned.
            await asyncio.gather(pending, return_exceptions=True)
            raise
    except BaseException:
        if not committed:
            await session.rollback()
            if created:
                target.unlink(missing_ok=True)
        raise
    # Keep the committed source/file if publication fails; retry uses the same ID.
    outcome = await dispatcher.send_import(session, source.id)
    return ImportAccepted(task_id=task.id, import_source_id=source.id, status=outcome.status)
