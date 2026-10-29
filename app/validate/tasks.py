# Задаёт HTTP-схемы создания и чтения задач, включая результат и ошибку.
from datetime import datetime
from typing import Annotated, Literal

from pydantic import BaseModel, ConfigDict, JsonValue, StringConstraints

from app.validate.common import Body, Id

TaskStatus = Literal["created", "failed", "successful"]
TaskType = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=100)]


class StoreTaskCreate(Body):
    store_id: Id
    type: TaskType = "run"


class ProductTaskCreate(Body):
    product_id: Id
    type: TaskType


class SaleTaskCreate(Body):
    sale_id: Id
    type: TaskType


class SalesmanTaskCreate(Body):
    salesman_id: Id
    type: TaskType


class TaskRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    dt_create: datetime
    dt_lastupdate: datetime
    type: str
    status: TaskStatus
    group_id: int
    created_by_user_id: int | None = None
    dt_published: datetime | None = None
    publish_error: str | None = None
    result: dict[str, JsonValue] | None = None
    error: str | None = None


class TaskPage(BaseModel):
    items: list[TaskRead]
    page_number: int
    page_size: int
    total: int
