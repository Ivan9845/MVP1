# Задаёт ответы загрузки CSV и источника с состоянием связанной задачи.
from datetime import datetime

from pydantic import BaseModel, ConfigDict

from app.validate.tasks import TaskRead, TaskStatus


class ImportSourceRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    dt: datetime
    filename: str
    type: str | None
    task_id: int | None
    imported_at: datetime | None
    row_count: int
    task: TaskRead | None


class ImportAccepted(BaseModel):
    task_id: int
    import_source_id: int
    status: TaskStatus


class ImportSourcePage(BaseModel):
    items: list[ImportSourceRead]
    page_number: int
    page_size: int
    total: int
