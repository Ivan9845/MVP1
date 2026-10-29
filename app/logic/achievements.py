# Читает и создаёт достижения через доступного пользователю продавца.
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import Achievement, Salesman
from app.db.queries import commit, require
from app.validate.achievements import AchievementCreate


# Возвращает достижения доступного пользователю продавца.
async def list_achievements(session: AsyncSession, salesman_id: int):
    await require(session, Salesman, salesman_id)
    return list(
        (
            await session.scalars(
                select(Achievement)
                .where(Achievement.salesman_id == salesman_id)
                .order_by(Achievement.id)
            )
        ).all()
    )


# Создаёт достижение для доступного продавца и сохраняет его в БД.
async def create_achievement(session: AsyncSession, salesman_id: int, data: AchievementCreate):
    await require(session, Salesman, salesman_id)
    item = Achievement(salesman_id=salesman_id, description=data.description)
    session.add(item)
    await commit(session)
    return item
