# Создаёт личного dev-admin или явно сбрасывает пароль существующего dev-admin.
"""Explicit local-only bootstrap of a personal administrator; never public registration."""

import argparse
import asyncio
import getpass

from sqlalchemy import select

from app.auth.security import hash_password
from app.auth.users import _audit
from app.core.config import Settings
from app.core.db import Database
from app.db.models import User
from scripts.create_schema import require_local_dev


# Создаёт личного dev-admin или явно обновляет пароль существующего dev-admin.
async def create_dev_admin(settings, name, password, *, reset_password=False):
    require_local_dev(settings.database_url, settings.environment)
    if not name.strip() or len(name) > 255 or name.casefold() in {"admin", "administrator", "root"}:
        raise ValueError("Use a personal login, not a shared administrator account")
    if len(password) < 12 or len(password) > 1024:
        raise ValueError("Password length must be 12..1024 characters")
    password_hash = await hash_password(password)
    database = Database(settings.database_url, schema=settings.database_schema)
    try:
        async with database.system_session() as session:
            user = await session.scalar(select(User).where(User.name == name).with_for_update())
            if user is not None:
                if not reset_password or not user.is_admin:
                    raise ValueError(
                        "Account exists; --reset-password only resets an existing dev administrator"
                    )
                user.hash = password_hash
            else:
                user = User(name=name, hash=password_hash, is_admin=True, groups=[])
                session.add(user)
            await session.commit()
            _audit(None, user.id, None, True, "local_bootstrap")
            return user.id
    finally:
        await database.dispose()


# Читает имя аккаунта и приватный пароль и запускает локальное создание dev-admin.
def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--name", required=True)
    parser.add_argument("--reset-password", action="store_true")
    args = parser.parse_args()
    settings = Settings()
    password = (
        settings.demo_admin_password.get_secret_value()
        if settings.demo_admin_password
        else getpass.getpass("Private dev administrator password: ")
    )
    id = asyncio.run(
        create_dev_admin(settings, args.name.strip(), password, reset_password=args.reset_password)
    )
    print("Personal dev administrator ready; user ID:", id)


if __name__ == "__main__":
    main()
