# Задаёт схемы создания, замены, выдачи и пагинации тегов.
from typing import Annotated

from pydantic import BaseModel, ConfigDict, StringConstraints

from app.validate.common import Body, Name

TagName = Annotated[Name, StringConstraints(pattern=r"^[^\x00]+$")]


class TagCreate(Body):
    name: TagName


class TagsReplace(Body):
    tags: list[TagName]


class TagRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    name: str


class TagPage(BaseModel):
    items: list[TagRead]
    page_number: int
    page_size: int
    total: int
