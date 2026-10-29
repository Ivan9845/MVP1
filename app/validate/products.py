# Задаёт схемы создания, изменения и выдачи товаров.
from pydantic import BaseModel, ConfigDict

from app.validate.common import Body, Id, Name


class ProductCreate(Body):
    name: Name
    group_id: Id
    store_selector_id: Id | None = None


class ProductUpdate(ProductCreate):
    pass


class ProductRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    name: str
    group_id: int
    store_selector_id: int | None


class ProductPage(BaseModel):
    items: list[ProductRead]
    page_number: int
    page_size: int
    total: int
