# Задаёт схемы запросов и ответов для списков правил и их строк.
from pydantic import BaseModel, ConfigDict

from app.validate.common import Body, Id, Text


class RulesListCreate(Body):
    name: Text
    group_id: Id


class RuleCreate(Body):
    rule: Text


class RuleRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    rule: str


class RulesListSummary(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    name: str
    group_id: int


class RulesListRead(RulesListSummary):
    rules: list[RuleRead]
