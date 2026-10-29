# Задаёт схемы создания, изменения и выдачи продавцов.
from pydantic import BaseModel, ConfigDict

from app.validate.common import Body, Id, Name


class SalesmanCreate(Body):
    name: Name
    group_id: Id
    store_selector_id: Id | None = None


class SalesmanUpdate(SalesmanCreate):
    pass


class SalesmanRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    name: str
    group_id: int
    store_selector_id: int | None


class SalesmanPage(BaseModel):
    items: list[SalesmanRead]
    page_number: int
    page_size: int
    total: int
