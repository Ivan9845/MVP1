# Определяет пользователя по Bearer JWT и предоставляет зависимости проверки прав.
from typing import Annotated

from fastapi import Depends, HTTPException, Request
from fastapi.security import OAuth2PasswordBearer
from jwt.exceptions import InvalidTokenError
from sqlalchemy import select
from sqlalchemy.orm import selectinload

from app.auth.permissions import AccessContext, require_admin
from app.auth.security import token_user_id
from app.db.models import User

oauth2 = OAuth2PasswordBearer(tokenUrl="auth/login")


# Проверяет Bearer JWT и загружает актуальные права пользователя из БД.
async def current_user(request: Request, token: Annotated[str, Depends(oauth2)]) -> AccessContext:
    failure = HTTPException(
        status_code=401,
        detail="Invalid or expired credentials",
        headers={"WWW-Authenticate": "Bearer"},
    )
    try:
        user_id = token_user_id(token, request.app.state.settings.jwt_secret.get_secret_value())
    except InvalidTokenError:
        raise failure from None
    async with request.app.state.database.system_session() as session:
        user = await session.scalar(
            select(User).where(User.id == user_id).options(selectinload(User.groups))
        )
        if user is None:
            raise failure
        return AccessContext(user.id, frozenset(group.id for group in user.groups), user.is_admin)


CurrentUser = Annotated[AccessContext, Depends(current_user)]


# Возвращает текущего пользователя только при наличии прав администратора.
async def current_admin(context: CurrentUser) -> AccessContext:
    require_admin(context)
    return context


CurrentAdmin = Annotated[AccessContext, Depends(current_admin)]
