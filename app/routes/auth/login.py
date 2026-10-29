# Предоставляет HTTP-вход по OAuth2 form и получение профиля текущего пользователя.
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.security import OAuth2PasswordRequestForm

from app.auth import users
from app.auth.current_user import CurrentUser
from app.auth.security import issue_token
from app.validate.auth import Token, UserRead

router = APIRouter(prefix="/auth", tags=["authentication"])


# Проверяет form-логин и пароль и выдаёт Bearer JWT при успешном входе.
@router.post("/login", response_model=Token)
async def login(request: Request, form: Annotated[OAuth2PasswordRequestForm, Depends()]):
    user_id = await users.authenticate(request.app.state.database, form.username, form.password)
    if user_id is None:
        raise HTTPException(
            status_code=401,
            detail="Incorrect username or password",
            headers={"WWW-Authenticate": "Bearer"},
        )
    settings = request.app.state.settings
    return Token(
        access_token=issue_token(
            user_id, settings.jwt_secret.get_secret_value(), settings.jwt_expire_minutes
        )
    )


# Возвращает профиль пользователя, определённого по Bearer JWT.
@router.get("/me", response_model=UserRead)
async def me(context: CurrentUser, request: Request):
    return await users.profile(request.app.state.database, context)
