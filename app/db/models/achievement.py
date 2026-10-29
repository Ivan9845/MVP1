# Описывает достижение, принадлежащее конкретному продавцу.
from __future__ import annotations

from typing import TYPE_CHECKING

from sqlalchemy import ForeignKey, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.models.base import Base

if TYPE_CHECKING:
    from app.db.models.salesman import Salesman


class Achievement(Base):
    __tablename__ = "achievements"
    id: Mapped[int] = mapped_column(primary_key=True)
    salesman_id: Mapped[int] = mapped_column(ForeignKey("salesmen.id"), index=True)
    description: Mapped[str] = mapped_column(Text)
    salesman: Mapped[Salesman] = relationship(back_populates="achievements", lazy="raise")
