# Предоставляет HTTP-операции admin для создания пользователей и изменения их прав.
from typing import Annotated

from fastapi import APIRouter, Path, Request

from app.auth import users
from app.auth.current_user import CurrentUser
from app.validate.auth import AdminUpdate, GroupsUpdate, PasswordUpdate, UserCreate, UserRead

router = APIRouter(prefix="/auth/users", tags=["user administration"])


# Принимает запрос на изменение прав admin и возвращает обновлённый профиль.
@router.put("/{id}/admin", response_model=UserRead)
async def change_admin(
    id: Annotated[int, Path(gt=0)], data: AdminUpdate, context: CurrentUser, request: Request
):
    return await users.change_admin(request.app.state.database, context, id, data.is_admin)


# Принимает admin-запрос на создание личного пользователя.
@router.post("", response_model=UserRead, status_code=201)
async def create_user(data: UserCreate, context: CurrentUser, request: Request):
    return await users.create_user(request.app.state.database, context, data)


# Принимает admin-запрос на полную замену групп пользователя.
@router.put("/{id}/groups", response_model=UserRead)
async def change_groups(
    id: Annotated[int, Path(gt=0)], data: GroupsUpdate, context: CurrentUser, request: Request
):
    return await users.change_groups(request.app.state.database, context, id, data.groups)


# Принимает admin-запрос на сброс пароля пользователя.
@router.put("/{id}/password", response_model=UserRead)
async def reset_password(
    id: Annotated[int, Path(gt=0)], data: PasswordUpdate, context: CurrentUser, request: Request
):
    return await users.reset_password(
        request.app.state.database, context, id, data.password.get_secret_value()
    )
