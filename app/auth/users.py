# Реализует вход, чтение профиля и административные изменения пользователей с аудитом.
import json
import logging
from datetime import UTC, datetime

from sqlalchemy import func, select, text
from sqlalchemy.orm import selectinload

from app.auth.permissions import AccessContext, require_admin
from app.auth.security import hash_password, verify_password
from app.db.errors import Conflict, NotFound, PermissionDenied
from app.db.models import Group, User
from app.db.queries import commit, load_ids
from app.validate.auth import UserCreate, UserRead

logger = logging.getLogger("app.auth.audit")
logger.setLevel(logging.INFO)
if not logger.handlers:
    handler = logging.StreamHandler()
    handler.setFormatter(logging.Formatter("%(message)s"))
    logger.addHandler(handler)


# Проверяет логин и пароль и при необходимости обновляет параметры Argon2-хеша.
async def authenticate(database, name: str, password: str):
    async with database.system_session() as session:
        user = await session.scalar(select(User).where(User.name == name).with_for_update())
        valid, replacement = await verify_password(password, user.hash if user else None)
        if user is None or not valid:
            return None
        if replacement is not None:
            user.hash = replacement
            await session.commit()
        return user.id


# Возвращает актуальный профиль пользователя после проверки контекста доступа.
async def profile(database, context: AccessContext):
    from app.db.access import lock_request_context

    async with database.session(context) as session:
        user = await lock_request_context(session)
        return read_user(user)


# Записывает безопасное JSON-событие об изменении административных прав.
def _audit(actor_id, target_user_id, old, new, result):
    logger.info(
        json.dumps(
            {
                "event": "admin_change",
                "actor_id": actor_id,
                "target_user_id": target_user_id,
                "old_is_admin": old,
                "new_is_admin": new,
                "time": datetime.now(UTC).isoformat(),
                "result": result,
            }
        )
    )


# Преобразует пользователя в ответ API без пароля и хеша.
def read_user(user: User):
    return UserRead(
        id=user.id,
        name=user.name,
        is_admin=user.is_admin,
        groups=sorted(group.id for group in user.groups),
    )


# Сериализует admin-изменения и повторно проверяет права действующего пользователя.
async def _lock_actor(session, context: AccessContext):
    # All administrative user mutations use the same transaction lock. This
    # serializes concurrent demotions and ensures at least one admin remains.
    await session.execute(text("SELECT pg_advisory_xact_lock(2874202633)"))
    actor = await session.scalar(select(User).where(User.id == context.user_id).with_for_update())
    if actor is None:
        raise NotFound("Acting user not found")
    require_admin(AccessContext(actor.id, frozenset(), actor.is_admin))


# Меняет признак admin, защищает последнего администратора и пишет аудит.
async def change_admin(database, context: AccessContext, target_id: int, value: bool):
    old = None
    result = "failed"
    try:
        require_admin(context)
        async with database.system_session() as session:
            await _lock_actor(session, context)
            target = await session.scalar(
                select(User)
                .where(User.id == target_id)
                .options(selectinload(User.groups))
                .with_for_update()
            )
            if target is None:
                result = "not_found"
                raise NotFound("User not found")
            old = target.is_admin
            if old and not value:
                count = await session.scalar(
                    select(func.count()).select_from(User).where(User.is_admin.is_(True))
                )
                if count <= 1:
                    result = "last_admin_blocked"
                    raise Conflict("Cannot remove the last administrator")
            target.is_admin = value
            await commit(session)
            result = "success"
            return read_user(target)
    except PermissionDenied:
        result = "denied"
        raise
    finally:
        _audit(context.user_id, target_id, old, value, result)


# Создаёт личный аккаунт с Argon2-паролем и группами по запросу администратора.
async def create_user(database, context: AccessContext, data: UserCreate):
    require_admin(context)
    if data.name.casefold() in {"admin", "administrator", "root"}:
        raise Conflict("Use a personal account name")
    password_hash = await hash_password(data.password.get_secret_value())
    async with database.system_session() as session:
        await _lock_actor(session, context)
        groups = await load_ids(session, Group, data.groups)
        user = User(name=data.name, hash=password_hash, is_admin=data.is_admin, groups=groups)
        session.add(user)
        await commit(session)
        _audit(context.user_id, user.id, None, user.is_admin, "created")
        return read_user(user)


# Полностью заменяет группы пользователя по разрешённому admin-запросу.
async def change_groups(database, context: AccessContext, target_id: int, group_ids: list[int]):
    require_admin(context)
    async with database.system_session() as session:
        await _lock_actor(session, context)
        target = await session.scalar(
            select(User)
            .where(User.id == target_id)
            .options(selectinload(User.groups))
            .with_for_update()
        )
        if target is None:
            raise NotFound("User not found")
        groups = await load_ids(session, Group, group_ids)
        target.groups = groups
        await commit(session)
        return read_user(target)


# Сохраняет новый Argon2-хеш пароля после проверки прав администратора.
async def reset_password(database, context: AccessContext, target_id: int, password: str):
    require_admin(context)
    password_hash = await hash_password(password)
    async with database.system_session() as session:
        await _lock_actor(session, context)
        target = await session.scalar(
            select(User)
            .where(User.id == target_id)
            .options(selectinload(User.groups))
            .with_for_update()
        )
        if target is None:
            raise NotFound("User not found")
        target.hash = password_hash
        await commit(session)
        logger.info(
            json.dumps(
                {
                    "event": "password_reset",
                    "actor_id": context.user_id,
                    "target_user_id": target_id,
                    "time": datetime.now(UTC).isoformat(),
                    "result": "success",
                }
            )
        )
        return read_user(target)
