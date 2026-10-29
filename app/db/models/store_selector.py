# Описывает подборку магазинов и её связи с товарами и продавцами.
from __future__ import annotations

from typing import TYPE_CHECKING

from sqlalchemy import ForeignKey, String
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.models.base import Base
from app.db.models.store import stores_store_selectors

if TYPE_CHECKING:
    from app.db.models.group import Group
    from app.db.models.product import Product
    from app.db.models.salesman import Salesman
    from app.db.models.store import Store


class StoreSelector(Base):
    __tablename__ = "store_selectors"

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(255), nullable=False, index=True)
    group_id: Mapped[int] = mapped_column(ForeignKey("groups.id"), nullable=False, index=True)
    group: Mapped[Group] = relationship(lazy="raise")
    products: Mapped[list[Product]] = relationship(back_populates="store_selector", lazy="raise")
    salesmen: Mapped[list[Salesman]] = relationship(back_populates="store_selector", lazy="raise")
    stores: Mapped[list[Store]] = relationship(
        secondary=stores_store_selectors,
        back_populates="selectors",
        lazy="raise",
        passive_deletes=True,
    )
