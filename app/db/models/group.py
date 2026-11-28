# Описывает группу, через которую пользователям предоставляется доступ к данным.
from __future__ import annotations

from typing import TYPE_CHECKING

from sqlalchemy import Index, String
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.models.base import Base

if TYPE_CHECKING:
    from app.db.models.user import User


class Group(Base):
    __tablename__ = "groups"
    __table_args__ = (Index("uq_groups_name", "name", unique=True),)

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    users: Mapped[list[User]] = relationship(
        secondary="groups_users", back_populates="groups", lazy="raise", passive_deletes=True
    )
