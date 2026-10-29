# Задаёт схемы создания и выдачи достижений продавца.
from pydantic import BaseModel, ConfigDict

from app.validate.common import Body, Text


class AchievementCreate(Body):
    description: Text


class AchievementRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: int
    salesman_id: int
    description: str
