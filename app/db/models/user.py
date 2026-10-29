# Описывает личный аккаунт: логин, хеш пароля, признак admin и членство в группах.
from __future__ import annotations

from typing import TYPE_CHECKING

from sqlalchemy import Boolean, Index, String
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.models.base import Base

if TYPE_CHECKING:
    from app.db.models.group import Group


class User(Base):
    __tablename__ = "users"
    __table_args__ = (Index("uq_users_name", "name", unique=True),)
    id: Mapped[int] = mapped_column(primary_key=True)
    name: Mapped[str] = mapped_column(String(255), index=True)
    hash: Mapped[str] = mapped_column(String(1024))
    is_admin: Mapped[bool] = mapped_column(Boolean, default=False)
    groups: Mapped[list[Group]] = relationship(
        secondary="groups_users", back_populates="users", lazy="raise", passive_deletes=True
    )
