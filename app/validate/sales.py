# Задаёт схемы продаж и преобразует связи с магазинами в список ID для ответа.
from datetime import datetime

from pydantic import AwareDatetime, BaseModel, Field

from app.validate.common import Body, Id


class SaleCreate(Body):
    dt: AwareDatetime
    group_id: Id
    product_id: Id
    import_source_id: Id | None = None
    stores: list[Id] = Field(default_factory=list)


class SaleUpdate(SaleCreate):
    pass


class SaleRead(BaseModel):
    id: int
    dt: datetime
    group_id: int
    product_id: int
    import_source_id: int | None
    stores: list[int]

    # Преобразует продажу ORM в ответ API со списком ID связанных магазинов.
    @classmethod
    def from_sale(cls, sale):
        return cls(
            id=sale.id,
            dt=sale.dt,
            group_id=sale.group_id,
            product_id=sale.product_id,
            import_source_id=sale.import_source_id,
            stores=sorted(store.id for store in sale.stores),
        )


class SalePage(BaseModel):
    items: list[SaleRead]
    page_number: int
    page_size: int
    total: int
