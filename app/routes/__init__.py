# Предоставляет HTTP-зависимости: сессию с правами пользователя и отправку задач.
"""HTTP dependencies shared by the two store route modules."""

from collections.abc import AsyncIterator
from typing import Annotated

from fastapi import Depends, Request
from sqlalchemy.ext.asyncio import AsyncSession

from app.auth.current_user import CurrentUser
from app.db.access import lock_request_context
from app.tasks.create import TaskDispatcher


# Открывает сессию запроса, привязывает права пользователя и удерживает их проверку.
async def get_session(request: Request, context: CurrentUser) -> AsyncIterator[AsyncSession]:
    async with request.app.state.database.session(context) as session:
        await lock_request_context(session)
        yield session


SessionDep = Annotated[AsyncSession, Depends(get_session)]


# Возвращает общий сервис отправки задач текущего API-приложения.
def get_dispatcher(request: Request) -> TaskDispatcher:
    return request.app.state.task_dispatcher


TaskDispatcherDep = Annotated[TaskDispatcher, Depends(get_dispatcher)]
