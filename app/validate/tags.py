# Задаёт схемы замены и выдачи тегов предметного объекта.
from typing import Annotated

from pydantic import BaseModel, ConfigDict, StringConstraints

from app.validate.common import Body, Name

TagName = Annotated[Name, StringConstraints(pattern=r"^[^\x00]+$")]


class TagsReplace(Body):
    tags: list[TagName]


class TagRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    name: str
