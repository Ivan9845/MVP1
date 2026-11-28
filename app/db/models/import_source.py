# Описывает CSV-источник, связанную задачу, время импорта и число созданных строк.
from __future__ import annotations

from datetime import UTC, datetime
from typing import TYPE_CHECKING

from sqlalchemy import CheckConstraint, DateTime, ForeignKey, Index, Integer, String, text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.models.base import Base

if TYPE_CHECKING:
    from app.db.models.sale import Sale
    from app.db.models.task import Task


class ImportSource(Base):
    __tablename__ = "import_sources"
    __table_args__ = (
        CheckConstraint("row_count >= 0", name="ck_import_sources_row_count"),
        Index("uq_import_sources_filename", "filename", unique=True),
        Index("uq_import_sources_task_id", "task_id", unique=True),
    )
    id: Mapped[int] = mapped_column(primary_key=True)
    dt: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=lambda: datetime.now(UTC), index=True
    )
    filename: Mapped[str] = mapped_column(String(255))
    type: Mapped[str | None] = mapped_column(String(100))
    task_id: Mapped[int | None] = mapped_column(ForeignKey("tasks.id"))
    imported_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    row_count: Mapped[int] = mapped_column(Integer, default=0, server_default=text("0"))
    task: Mapped[Task | None] = relationship(lazy="raise")
    sales: Mapped[list[Sale]] = relationship(back_populates="import_source", lazy="raise")
