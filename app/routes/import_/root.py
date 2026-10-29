# Принимает CSV через HTTP и предоставляет просмотр источников и повторную отправку.
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, File, Form, Path, Query, Request, UploadFile

from app.auth.current_user import current_admin
from app.logic import import_sources
from app.routes import SessionDep, TaskDispatcherDep
from app.validate.import_sources import ImportAccepted, ImportSourcePage, ImportSourceRead

router = APIRouter(prefix="/import", tags=["import sources"], dependencies=[Depends(current_admin)])


# Читает загруженный файл небольшими порциями для сохранения на диск.
async def _chunks(file: UploadFile):
    while chunk := await file.read(64 * 1024):
        yield chunk


# Принимает multipart CSV и передаёт загрузку и создание задачи прикладному сценарию.
@router.post("", response_model=ImportAccepted, status_code=201)
async def upload_csv(
    request: Request,
    session: SessionDep,
    dispatcher: TaskDispatcherDep,
    type: Annotated[Literal["products"], Form()],
    group_id: Annotated[int, Form(gt=0, le=2147483647)],
    file: Annotated[UploadFile, File()],
):
    settings = request.app.state.settings
    try:
        return await import_sources.upload_source(
            session,
            file.filename or "",
            _chunks(file),
            type=type,
            group_id=group_id,
            dispatcher=dispatcher,
            upload_dir=settings.upload_dir,
            max_bytes=int(settings.import_max_file_size_mb * 1024 * 1024),
        )
    finally:
        await file.close()


# Возвращает страницу источников импорта с состоянием связанных задач.
@router.get("", response_model=ImportSourcePage)
async def list_sources(
    session: SessionDep,
    page_number: Annotated[int, Query(ge=1)] = 1,
    page_size: Annotated[int, Query(gt=0, le=200)] = 20,
):
    return await import_sources.list_sources(session, page_number=page_number, page_size=page_size)


# Находит источник импорта по ID и возвращает его вместе с задачей.
@router.get("/{id}", response_model=ImportSourceRead)
async def get_source(id: Annotated[int, Path(gt=0)], session: SessionDep):
    return await import_sources.get_source(session, id)


# Повторно отправляет импорт существующего источника без создания новой задачи.
@router.post("/{id}/retry", response_model=ImportAccepted)
async def retry_source(
    id: Annotated[int, Path(gt=0)], session: SessionDep, dispatcher: TaskDispatcherDep
):
    return await import_sources.retry_source(session, id, dispatcher)
