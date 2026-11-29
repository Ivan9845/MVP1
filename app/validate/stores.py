# Задаёт схемы запросов и ответов для магазинов и их подборок.
"""Request and response bodies for stores and store selectors."""

from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field, StringConstraints

PositiveId = Annotated[int, Field(gt=0, strict=True)]
Address = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=500)]
SelectorName = Annotated[
    str, StringConstraints(strip_whitespace=True, min_length=1, max_length=200)
]


class StoreCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    address: Address
    group_id: PositiveId
    rules_list_id: PositiveId | None = None


class StoreUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    address: Address
    group_id: PositiveId
    rules_list_id: PositiveId | None = None


class StoreRead(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: int
    address: str
    group_id: int


class StoreWithRulesRead(StoreRead):
    rules_list_id: int | None

    @classmethod
    def from_store(cls, store):
        return cls(
            id=store.id,
            address=store.address,
            group_id=store.group_id,
            rules_list_id=store.rules_list.id if store.rules_list is not None else None,
        )


class SelectorCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: SelectorName
    group_id: PositiveId
    stores: list[PositiveId]


class SelectorUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: SelectorName
    group_id: PositiveId
    stores: list[PositiveId]


class SelectorRead(BaseModel):
    id: int
    name: str
    group_id: int
    stores: list[int]

    # Преобразует подборку ORM в ответ API с упорядоченным списком ID магазинов.
    @classmethod
    def from_selector(cls, selector) -> "SelectorRead":
        return cls(
            id=selector.id,
            name=selector.name,
            group_id=selector.group_id,
            stores=sorted(store.id for store in selector.stores),
        )


class StorePage(BaseModel):
    items: list[StoreWithRulesRead]
    page_number: int
    page_size: int
    total: int


class SelectorPage(BaseModel):
    items: list[SelectorRead]
    page_number: int
    page_size: int
    total: int
