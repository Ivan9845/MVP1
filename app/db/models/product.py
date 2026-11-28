# Описывает товар, его группу, подборку магазинов, продажи, теги и задачи.
from __future__ import annotations

from typing import TYPE_CHECKING

from sqlalchemy import ForeignKey, Index, String
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.models.base import Base

if TYPE_CHECKING:
    from app.db.models.group import Group
    from app.db.models.sale import Sale
    from app.db.models.store_selector import StoreSelector
    from app.db.models.tag import Tag
    from app.db.models.task import Task


class Product(Base):
    __tablename__ = "products"
    __table_args__ = (Index("uq_products_name", "name", unique=True),)
    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(255))
    group_id: Mapped[int] = mapped_column(ForeignKey("groups.id"), index=True)
    store_selector_id: Mapped[int | None] = mapped_column(
        ForeignKey("store_selectors.id"), index=True
    )
    group: Mapped[Group] = relationship(lazy="raise")
    store_selector: Mapped[StoreSelector | None] = relationship(
        back_populates="products", lazy="raise"
    )
    sales: Mapped[list[Sale]] = relationship(back_populates="product", lazy="raise")
    tags: Mapped[list[Tag]] = relationship(
        secondary="products_tags", back_populates="products", lazy="raise", passive_deletes=True
    )
    tasks: Mapped[list[Task]] = relationship(
        secondary="products_tasks", back_populates="products", lazy="raise", passive_deletes=True
    )
