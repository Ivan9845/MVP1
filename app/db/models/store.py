# Описывает магазин и его связи с подборками, продажами, правилами, тегами и задачами.
from __future__ import annotations

from typing import TYPE_CHECKING

from sqlalchemy import Column, ForeignKey, Index, String, Table
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.models.base import Base

if TYPE_CHECKING:
    from app.db.models.group import Group
    from app.db.models.rules import RulesList
    from app.db.models.sale import Sale
    from app.db.models.store_selector import StoreSelector
    from app.db.models.tag import Tag
    from app.db.models.task import Task


stores_store_selectors = Table(
    "stores_store_selectors",
    Base.metadata,
    Column("store_id", ForeignKey("stores.id", ondelete="CASCADE"), primary_key=True),
    Column(
        "store_selector_id",
        ForeignKey("store_selectors.id", ondelete="CASCADE"),
        primary_key=True,
        index=True,
    ),
)


class Store(Base):
    __tablename__ = "stores"
    __table_args__ = (Index("uq_stores_address", "address", unique=True),)

    id: Mapped[int] = mapped_column(primary_key=True)
    address: Mapped[str] = mapped_column(String(1024), nullable=False)
    group_id: Mapped[int] = mapped_column(ForeignKey("groups.id"), nullable=False, index=True)
    rules_list_id: Mapped[int | None] = mapped_column(
        ForeignKey("rules_lists.id", ondelete="SET NULL"), index=True
    )
    group: Mapped[Group] = relationship(lazy="raise")
    sales: Mapped[list[Sale]] = relationship(
        secondary="sales_stores", back_populates="stores", lazy="raise", passive_deletes=True
    )
    rules_list: Mapped[RulesList | None] = relationship(back_populates="stores", lazy="raise")
    tags: Mapped[list[Tag]] = relationship(
        secondary="stores_tags", back_populates="stores", lazy="raise", passive_deletes=True
    )
    tasks: Mapped[list[Task]] = relationship(
        secondary="stores_tasks", back_populates="stores", lazy="raise", passive_deletes=True
    )
    selectors: Mapped[list[StoreSelector]] = relationship(
        secondary=stores_store_selectors,
        back_populates="stores",
        lazy="raise",
        passive_deletes=True,
    )
