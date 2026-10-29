# Хранит отметку о dev-seed, чтобы повторный запуск не создавал дубликаты данных.
"""Technical marker for an idempotent demo dataset; no public API."""

from datetime import UTC, datetime

from sqlalchemy import DateTime, String
from sqlalchemy.orm import Mapped, mapped_column

from app.db.models.base import Base


class DemoSeedRun(Base):
    __tablename__ = "demo_seed_runs"
    name: Mapped[str] = mapped_column(String(100), primary_key=True)
    seed: Mapped[int] = mapped_column()
    dt: Mapped[datetime] = mapped_column(DateTime(timezone=True), default=lambda: datetime.now(UTC))
