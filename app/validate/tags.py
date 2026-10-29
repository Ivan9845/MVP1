# Задаёт схемы создания, выдачи и пагинации тегов.
from pydantic import BaseModel, ConfigDict

from app.validate.common import Body, Name


class TagCreate(Body):
    name: Name


class TagRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    name: str


class TagPage(BaseModel):
    items: list[TagRead]
    page_number: int
    page_size: int
    total: int
