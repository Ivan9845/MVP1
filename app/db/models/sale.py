# Описывает продажу товара, источник импорта, связанные магазины, теги и задачи.
from __future__ import annotations

from datetime import datetime
from typing import TYPE_CHECKING

from sqlalchemy import DateTime, ForeignKey
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.models.base import Base

if TYPE_CHECKING:
    from app.db.models.group import Group
    from app.db.models.import_source import ImportSource
    from app.db.models.product import Product
    from app.db.models.store import Store
    from app.db.models.tag import Tag
    from app.db.models.task import Task


class Sale(Base):
    __tablename__ = "sales"
    id: Mapped[int] = mapped_column(primary_key=True)
    dt: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)
    group_id: Mapped[int] = mapped_column(ForeignKey("groups.id"), index=True)
    product_id: Mapped[int] = mapped_column(ForeignKey("products.id"), index=True)
    import_source_id: Mapped[int | None] = mapped_column(
        ForeignKey("import_sources.id"), index=True
    )
    group: Mapped[Group] = relationship(lazy="raise")
    product: Mapped[Product] = relationship(back_populates="sales", lazy="raise")
    import_source: Mapped[ImportSource | None] = relationship(back_populates="sales", lazy="raise")
    stores: Mapped[list[Store]] = relationship(
        secondary="sales_stores", back_populates="sales", lazy="raise", passive_deletes=True
    )
    tags: Mapped[list[Tag]] = relationship(
        secondary="sales_tags", back_populates="sales", lazy="raise", passive_deletes=True
    )
    tasks: Mapped[list[Task]] = relationship(
        secondary="sales_tasks", back_populates="sales", lazy="raise", passive_deletes=True
    )
