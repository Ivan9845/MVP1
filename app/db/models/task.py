# Описывает задание: инициатор, группа, публикация, статус, результат и ошибка.
from __future__ import annotations

from datetime import UTC, datetime
from typing import TYPE_CHECKING, Any

from sqlalchemy import CheckConstraint, DateTime, ForeignKey, String, Text
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.models.base import Base

if TYPE_CHECKING:
    from app.db.models.product import Product
    from app.db.models.sale import Sale
    from app.db.models.salesman import Salesman
    from app.db.models.store import Store


class Task(Base):
    __tablename__ = "tasks"
    __table_args__ = (
        CheckConstraint("status IN ('created', 'failed', 'successful')", name="ck_tasks_status"),
    )
    id: Mapped[int] = mapped_column(primary_key=True)
    dt_create: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=lambda: datetime.now(UTC)
    )
    dt_lastupdate: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=lambda: datetime.now(UTC),
        onupdate=lambda: datetime.now(UTC),
    )
    type: Mapped[str] = mapped_column(String(100), index=True)
    status: Mapped[str] = mapped_column(String(32), default="created", index=True)
    group_id: Mapped[int] = mapped_column(ForeignKey("groups.id"), index=True)
    created_by_user_id: Mapped[int | None] = mapped_column(
        ForeignKey("users.id", ondelete="SET NULL"), index=True
    )
    dt_published: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    publish_error: Mapped[str | None] = mapped_column(Text)
    result: Mapped[dict[str, Any] | None] = mapped_column(JSONB(none_as_null=True))
    error: Mapped[str | None] = mapped_column(Text)
    products: Mapped[list[Product]] = relationship(
        secondary="products_tasks", back_populates="tasks", lazy="raise", passive_deletes=True
    )
    sales: Mapped[list[Sale]] = relationship(
        secondary="sales_tasks", back_populates="tasks", lazy="raise", passive_deletes=True
    )
    stores: Mapped[list[Store]] = relationship(
        secondary="stores_tasks", back_populates="tasks", lazy="raise", passive_deletes=True
    )
    salesmen: Mapped[list[Salesman]] = relationship(
        secondary="salesmen_tasks", back_populates="tasks", lazy="raise", passive_deletes=True
    )
