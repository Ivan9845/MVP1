# Описывает продавца и его связи с подборкой магазинов, достижениями, тегами и задачами.
from __future__ import annotations

from typing import TYPE_CHECKING

from sqlalchemy import ForeignKey, Index, String
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.models.base import Base

if TYPE_CHECKING:
    from app.db.models.achievement import Achievement
    from app.db.models.group import Group
    from app.db.models.store_selector import StoreSelector
    from app.db.models.tag import Tag
    from app.db.models.task import Task


class Salesman(Base):
    __tablename__ = "salesmen"
    __table_args__ = (Index("uq_salesmen_name", "name", unique=True),)
    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(255))
    group_id: Mapped[int] = mapped_column(ForeignKey("groups.id"), index=True)
    store_selector_id: Mapped[int | None] = mapped_column(
        ForeignKey("store_selectors.id"), index=True
    )
    group: Mapped[Group] = relationship(lazy="raise")
    store_selector: Mapped[StoreSelector | None] = relationship(
        back_populates="salesmen", lazy="raise"
    )
    achievements: Mapped[list[Achievement]] = relationship(back_populates="salesman", lazy="raise")
    tags: Mapped[list[Tag]] = relationship(
        secondary="salesmen_tags", back_populates="salesmen", lazy="raise", passive_deletes=True
    )
    tasks: Mapped[list[Task]] = relationship(
        secondary="salesmen_tasks", back_populates="salesmen", lazy="raise", passive_deletes=True
    )
