# Проверяет вход, JWT, профиль, аудит и защиту последнего администратора.
import asyncio
import json
import logging

import jwt

from app.auth.security import issue_token
from app.db.models import User


# Проверяет успешный вход, профиль и отсутствие хеша пароля в ответе.
async def test_login_me_and_no_hash(raw_client, auth_users):
    response = await raw_client.post(
        "/auth/login", data={"username": "user_a", "password": "security-test-password"}
    )
    assert response.status_code == 200, response.text
    assert response.json()["token_type"] == "bearer"
    me = await raw_client.get(
        "/auth/me", headers={"Authorization": "Bearer " + response.json()["access_token"]}
    )
    assert me.status_code == 200
    assert me.json() == {
        "id": auth_users["users"]["user_a"],
        "name": "user_a",
        "is_admin": False,
        "groups": auth_users["groups"][:1],
    }
    assert "hash" not in me.json() and "password" not in me.json()


# Проверяет 401 для неверных данных входа, отсутствующего и недействительного JWT.
async def test_wrong_unknown_missing_bad_expired(raw_client, auth_users, app):
    wrong = await raw_client.post("/auth/login", data={"username": "user_a", "password": "wrong"})
    unknown = await raw_client.post(
        "/auth/login", data={"username": "unknown", "password": "wrong"}
    )
    assert wrong.status_code == unknown.status_code == 401
    assert wrong.json() == unknown.json()
    assert (await raw_client.get("/auth/me")).status_code == 401
    assert (await raw_client.get("/stores")).status_code == 401
    assert (await raw_client.get("/health")).status_code == 200
    assert (await raw_client.get("/docs")).status_code == 200
    expired = issue_token(
        auth_users["users"]["user_a"], app.state.settings.jwt_secret.get_secret_value(), -1
    )
    for token in ("not-a-jwt", expired):
        assert (
            await raw_client.get("/auth/me", headers={"Authorization": "Bearer " + token})
        ).status_code == 401


# Проверяет аудит изменений admin и отзыв прав с ранее выданным токеном.
async def test_admin_changes_are_audited_and_revoked_without_new_token(
    raw_client, auth_users, auth_headers, caplog
):
    target = auth_users["users"]["user_a"]
    path = f"/auth/users/{target}/admin"
    with caplog.at_level(logging.INFO, logger="app.auth.audit"):
        denied = await raw_client.put(path, json={"is_admin": True}, headers=auth_headers())
        assert denied.status_code == 403
        granted = await raw_client.put(
            path, json={"is_admin": True}, headers=auth_headers("operator.personal")
        )
        assert granted.status_code == 200, granted.text
        assert (await raw_client.get("/auth/me", headers=auth_headers())).json()["is_admin"]
        revoked = await raw_client.put(
            path, json={"is_admin": False}, headers=auth_headers("operator.personal")
        )
        assert revoked.status_code == 200
        assert not (await raw_client.get("/auth/me", headers=auth_headers())).json()["is_admin"]
    events = [
        json.loads(record.message) for record in caplog.records if record.name == "app.auth.audit"
    ]
    assert [event["result"] for event in events] == ["denied", "success", "success"]
    assert all(event["target_user_id"] == target and "time" in event for event in events)
    assert "security-test-password" not in caplog.text and "access_token" not in caplog.text


# Проверяет защиту последнего admin, включая конкурентное снятие прав.
async def test_last_admin_and_concurrent_self_demotions(raw_client, auth_users, auth_headers):
    admin = auth_users["users"]["operator.personal"]
    denied = await raw_client.put(
        f"/auth/users/{admin}/admin",
        json={"is_admin": False},
        headers=auth_headers("operator.personal"),
    )
    assert denied.status_code == 409
    await raw_client.put(
        f"/auth/users/{auth_users['users']['user_a']}/admin",
        json={"is_admin": True},
        headers=auth_headers("operator.personal"),
    )
    responses = await asyncio.gather(
        raw_client.put(
            f"/auth/users/{admin}/admin",
            json={"is_admin": False},
            headers=auth_headers("operator.personal"),
        ),
        raw_client.put(
            f"/auth/users/{auth_users['users']['user_a']}/admin",
            json={"is_admin": False},
            headers=auth_headers(),
        ),
    )
    assert sorted(response.status_code for response in responses) == [200, 409]


# Проверяет отсутствие доверенных ролей в JWT и безопасный отказ для неверного хеша.
async def test_jwt_has_no_trusted_roles_and_stored_hash_failure_is_safe(
    raw_client, auth_users, auth_headers, db, app
):
    token = auth_headers()["Authorization"].removeprefix("Bearer ")
    payload = jwt.decode(
        token, app.state.settings.jwt_secret.get_secret_value(), algorithms=["HS256"]
    )
    assert "group_ids" not in payload and "is_admin" not in payload
    async with db.system_session() as session:
        user = await session.get(User, auth_users["users"]["user_a"])
        user.hash = "unsupported-hash"
        await session.commit()
    response = await raw_client.post(
        "/auth/login", data={"username": "user_a", "password": "security-test-password"}
    )
    assert response.status_code == 401
