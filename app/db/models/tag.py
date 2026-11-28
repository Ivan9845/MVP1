# Описывает общий тег и его связи с товарами, продажами, магазинами и продавцами.
from __future__ import annotations

from typing import TYPE_CHECKING

from sqlalchemy import Index, String
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.models.base import Base

if TYPE_CHECKING:
    from app.db.models.product import Product
    from app.db.models.sale import Sale
    from app.db.models.salesman import Salesman
    from app.db.models.store import Store


class Tag(Base):
    __tablename__ = "tags"
    __table_args__ = (Index("uq_tags_name", "name", unique=True),)
    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(255))
    products: Mapped[list[Product]] = relationship(
        secondary="products_tags", back_populates="tags", lazy="raise", passive_deletes=True
    )
    sales: Mapped[list[Sale]] = relationship(
        secondary="sales_tags", back_populates="tags", lazy="raise", passive_deletes=True
    )
    stores: Mapped[list[Store]] = relationship(
        secondary="stores_tags", back_populates="tags", lazy="raise", passive_deletes=True
    )
    salesmen: Mapped[list[Salesman]] = relationship(
        secondary="salesmen_tags", back_populates="tags", lazy="raise", passive_deletes=True
    )
