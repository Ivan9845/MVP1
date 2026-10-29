# Описывает группу, через которую пользователям предоставляется доступ к данным.
from __future__ import annotations

from typing import TYPE_CHECKING

from sqlalchemy import String
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.models.base import Base

if TYPE_CHECKING:
    from app.db.models.user import User


class Group(Base):
    __tablename__ = "groups"

    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    users: Mapped[list[User]] = relationship(
        secondary="groups_users", back_populates="groups", lazy="raise", passive_deletes=True
    )
