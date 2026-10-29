# Хеширует пароли Argon2, проверяет их и создаёт или проверяет JWT.
import asyncio
from datetime import UTC, datetime, timedelta

import jwt
from jwt.exceptions import InvalidTokenError
from pwdlib import PasswordHash
from pwdlib.exceptions import UnknownHashError

_passwords = PasswordHash.recommended()
_dummy = None


# Создаёт Argon2-хеш пароля в рабочем потоке, не блокируя event loop.
async def hash_password(password: str) -> str:
    return await asyncio.to_thread(_passwords.hash, password)


# Готовит хеш для проверки пароля неизвестного пользователя без раскрытия логина.
async def dummy_hash() -> str:
    global _dummy
    if _dummy is None:
        _dummy = await hash_password("dummy-verification-value-never-used-for-login")
    return _dummy


# Проверяет пароль и определяет, нужно ли обновить параметры сохранённого хеша.
def _verify(password: str, stored_hash: str, dummy: str):
    # Unsupported legacy formats fail closed; an administrator must reset them.
    try:
        return _passwords.verify_and_update(password, stored_hash)
    except (UnknownHashError, ValueError, TypeError):
        _passwords.verify(password, dummy)
        return False, None


# Проверяет пароль в рабочем потоке и возвращает результат и возможный новый хеш.
async def verify_password(password: str, stored_hash: str | None):
    dummy = await dummy_hash()
    return await asyncio.to_thread(_verify, password, stored_hash or dummy, dummy)


# Создаёт подписанный JWT с ID пользователя и сроком действия.
def issue_token(user_id: int, secret: str, minutes: int = 30) -> str:
    now = datetime.now(UTC)
    return jwt.encode(
        {"sub": str(user_id), "iat": now, "exp": now + timedelta(minutes=minutes)},
        secret,
        algorithm="HS256",
    )


# Проверяет подпись и срок JWT и извлекает положительный ID пользователя.
def token_user_id(token: str, secret: str) -> int:
    data = jwt.decode(token, secret, algorithms=["HS256"], options={"require": ["sub", "exp"]})
    try:
        value = int(data["sub"])
        if value <= 0:
            raise ValueError
        return value
    except (ValueError, TypeError) as exc:
        raise InvalidTokenError("Invalid subject") from exc


# Читает срок действия JWT, уже проверенного зависимостью current_user.
def authenticated_token_expiry(token: str, secret: str) -> float:
    # current_user already validated expiry. Avoid a second check racing with exp.
    return float(
        jwt.decode(
            token, secret, algorithms=["HS256"], options={"verify_exp": False, "require": ["exp"]}
        )["exp"]
    )
