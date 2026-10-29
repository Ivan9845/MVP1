# Задаёт схемы токена, профиля и административных запросов без выдачи хеша пароля.
from pydantic import Field, SecretStr

from app.validate.common import Body, Id, Name


class Token(Body):
    access_token: str
    token_type: str = "bearer"


class UserRead(Body):
    id: int
    name: str
    is_admin: bool
    groups: list[int]


class AdminUpdate(Body):
    is_admin: bool


class GroupsUpdate(Body):
    groups: list[Id]


class UserCreate(Body):
    name: Name
    password: SecretStr = Field(min_length=12, max_length=1024)
    groups: list[Id] = Field(default_factory=list)
    is_admin: bool = False


class PasswordUpdate(Body):
    password: SecretStr = Field(min_length=12, max_length=1024)
