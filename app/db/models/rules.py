# Описывает списки правил для магазинов и отдельные правила внутри списков.
from __future__ import annotations

from typing import TYPE_CHECKING

from sqlalchemy import ForeignKey, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.models.base import Base

if TYPE_CHECKING:
    from app.db.models.group import Group
    from app.db.models.store import Store


class RulesList(Base):
    __tablename__ = "rules_lists"
    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(Text)
    group_id: Mapped[int] = mapped_column(ForeignKey("groups.id"), index=True)
    group: Mapped[Group] = relationship(lazy="raise")
    stores: Mapped[list[Store]] = relationship(
        back_populates="rules_list", lazy="raise", passive_deletes="all"
    )
    rules: Mapped[list[Rule]] = relationship(
        back_populates="rules_list",
        lazy="raise",
        cascade="all, delete-orphan",
        passive_deletes=True,
        order_by="Rule.id",
    )


class Rule(Base):
    __tablename__ = "rules"
    id: Mapped[int] = mapped_column(primary_key=True)
    rules_list_id: Mapped[int] = mapped_column(
        ForeignKey("rules_lists.id", ondelete="CASCADE"), index=True
    )
    rule: Mapped[str] = mapped_column(Text)
    rules_list: Mapped[RulesList] = relationship(back_populates="rules", lazy="raise")
