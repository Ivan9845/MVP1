# Задаёт схемы списков правил магазина и полной замены их агрегата.
from pydantic import BaseModel

from app.validate.common import Body, Id, Text


class RulesListCreate(Body):
    rules: list[Text]


class RulesListInput(RulesListCreate):
    id: Id | None = None


class RulesReplace(Body):
    lists: list[RulesListInput]


class RulesListRead(BaseModel):
    id: int
    group_id: int
    rules: list[str]

    # Преобразует список правил ORM в ответ API с упорядоченными строками правил.
    @classmethod
    def from_list(cls, item):
        return cls(id=item.id, group_id=item.group_id, rules=[rule.rule for rule in item.rules])


class RulesRead(BaseModel):
    lists: list[RulesListRead]
