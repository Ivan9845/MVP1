# Проверяет пограничные случаи токенов, паролей, создания пользователей и auth-защиты.
import threading

import jwt

from app.auth import security
from app.db.models import User


# Проверяет, что роли в JWT не заменяют актуальные права из БД.
async def test_forged_role_claims_do_not_override_database_roles(
    raw_client, auth_users, auth_headers, app
):
    token = auth_headers()["Authorization"].removeprefix("Bearer ")
    secret = app.state.settings.jwt_secret.get_secret_value()
    payload = jwt.decode(token, secret, algorithms=["HS256"])
    payload.update(is_admin=True, group_ids=auth_users["groups"])
    headers = {"Authorization": "Bearer " + jwt.encode(payload, secret, algorithm="HS256")}
    me = await raw_client.get("/auth/me", headers=headers)
    assert not me.json()["is_admin"] and me.json()["groups"] == auth_users["groups"][:1]
    assert (await raw_client.get("/import", headers=headers)).status_code == 403


# Проверяет admin-создание, уникальность логина и безопасные ошибки валидации пароля.
async def test_admin_user_creation_unique_login_and_secret_safe_validation(
    raw_client, auth_users, auth_headers
):
    headers = auth_headers("operator.personal")
    data = {
        "name": "new.personal",
        "password": "private-test-password-long",
        "groups": auth_users["groups"][:1],
    }
    response = await raw_client.post("/auth/users", json=data, headers=headers)
    assert response.status_code == 201, response.text
    assert "hash" not in response.json() and "password" not in response.json()
    assert (await raw_client.post("/auth/users", json=data, headers=headers)).status_code == 409
    assert (
        await raw_client.post(
            "/auth/users", json={**data, "name": "denied"}, headers=auth_headers()
        )
    ).status_code == 403
    invalid = await raw_client.post(
        "/auth/users", json={**data, "password": "tinySecret"}, headers=headers
    )
    assert invalid.status_code == 422 and "tinySecret" not in invalid.text


# Проверяет выполнение хеширования и проверки пароля в рабочем потоке.
async def test_password_work_is_off_the_event_loop(monkeypatch):
    main_thread = threading.get_ident()
    threads = []

    class Checker:
        # Запоминает поток вызова тестового хеширования пароля.
        def hash(self, password):
            threads.append(threading.get_ident())
            return "test hash"

        # Запоминает поток вызова тестовой проверки пароля.
        def verify_and_update(self, password, stored_hash):
            threads.append(threading.get_ident())
            return True, None

    monkeypatch.setattr(security, "_passwords", Checker())
    await security.hash_password("test")
    await security.verify_password("test", "test hash")
    assert len(threads) >= 2 and all(value != main_thread for value in threads)


# Проверяет, что старый формат хеша требует явного admin-сброса пароля.
async def test_legacy_demo_password_requires_explicit_admin_reset(
    raw_client, auth_headers, auth_users, db
):
    from app.db.models import User

    async with db.system_session() as session:
        user = await session.get(User, auth_users["users"]["user_a"])
        user.hash = "$scrypt$legacy-format"
        await session.commit()
    assert (
        await raw_client.post(
            "/auth/login", data={"username": "user_a", "password": "security-test-password"}
        )
    ).status_code == 401
    path = f"/auth/users/{auth_users['users']['user_a']}/password"
    assert (
        await raw_client.put(
            path, json={"password": "new-private-password"}, headers=auth_headers()
        )
    ).status_code == 403
    response = await raw_client.put(
        path, json={"password": "new-private-password"}, headers=auth_headers("operator.personal")
    )
    assert response.status_code == 200, response.text
    assert "hash" not in response.json() and "password" not in response.json()
    assert (
        await raw_client.post(
            "/auth/login", data={"username": "user_a", "password": "new-private-password"}
        )
    ).status_code == 200


# Проверяет auth-защиту всех доменных маршрутов и отказ токену удалённого пользователя.
async def test_deleted_user_and_every_domain_route_require_auth(
    raw_client, auth_users, auth_headers, app, db
):
    for path, methods in app.openapi()["paths"].items():
        if path in {"/health", "/auth/login"}:
            continue
        url = path.replace("{id}", "1").replace("{tag_id}", "1").replace("{store_id}", "1")
        for method in methods:
            if method not in {"get", "put", "post", "delete", "patch"}:
                continue
            response = await raw_client.request(method, url)
            assert response.status_code == 401, (method, url, response.text)
    headers = auth_headers()
    async with db.system_session() as session:
        user = await session.get(User, auth_users["users"]["user_a"])
        await session.delete(user)
        await session.commit()
    assert (await raw_client.get("/auth/me", headers=headers)).status_code == 401
