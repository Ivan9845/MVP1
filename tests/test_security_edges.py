# Проверяет вложенные ресурсы, устаревшие права и конкурентный отзыв доступа.
import asyncio

import pytest
from sqlalchemy import select, text
from sqlalchemy.orm import joinedload, lazyload
from test_access import context
from test_access import security_data as security_data

from app.auth import users
from app.db.access import lock_request_context
from app.db.errors import NotFound, PermissionDenied
from app.db.models import (
    Achievement,
    ImportSource,
    Product,
    Rule,
    RulesList,
    Sale,
    Salesman,
    Store,
    StoreSelector,
)


# Проверяет create/update и смену группы для всех основных CRUD-ресурсов.
@pytest.mark.parametrize(
    "resource,model",
    [
        ("stores", Store),
        ("stores/selector", StoreSelector),
        ("products", Product),
        ("sales", Sale),
        ("salesmen", Salesman),
    ],
)
async def test_create_and_update_access_for_all_crud_resources(
    raw_client, auth_headers, auth_users, security_data, resource, model
):
    group_a, group_b, _ = auth_users["groups"]
    if model is Store:
        data = {"address": "New own store", "group_id": group_a}
    elif model is StoreSelector:
        data = {"name": "New selector", "group_id": group_a, "stores": [security_data[Store][0]]}
    elif model is Sale:
        data = {
            "dt": "2026-10-01T00:00:00Z",
            "group_id": group_a,
            "product_id": security_data[Product][0],
            "stores": [security_data[Store][0]],
        }
    else:
        data = {
            "name": "New own record",
            "group_id": group_a,
            "store_selector_id": security_data[StoreSelector][0],
        }
    created = await raw_client.post("/" + resource, json=data, headers=auth_headers())
    assert created.status_code == 201, created.text
    denied = await raw_client.post(
        "/" + resource, json={**data, "group_id": group_b}, headers=auth_headers()
    )
    assert denied.status_code == 403, denied.text
    path = f"/{resource}/{security_data[model][1]}"
    before = (await raw_client.get(path, headers=auth_headers("operator.personal"))).json()
    denied = await raw_client.put(path, json=data, headers=auth_headers())
    assert denied.status_code == 404, denied.text
    assert (await raw_client.get(path, headers=auth_headers("operator.personal"))).json() == before


# Проверяет доступ к родителям в HTTP и отсутствие ORM-фильтра на их дочерних строках.
async def test_nested_routes_check_parent_and_children_have_no_separate_scope(
    db, auth_users, security_data, raw_client, auth_headers
):
    assert (
        await raw_client.post(
            f"/rules-lists/{security_data[RulesList][1]}/rules",
            json={"rule": "Forbidden"},
            headers=auth_headers(),
        )
    ).status_code == 404
    assert (
        await raw_client.post(
            f"/salesmen/{security_data[Salesman][1]}/achievements",
            json={"description": "Forbidden"},
            headers=auth_headers(),
        )
    ).status_code == 404
    for child in (
        Rule(rules_list_id=security_data[RulesList][1], rule="New child"),
        Achievement(salesman_id=security_data[Salesman][1], description="New child"),
    ):
        async with db.session(context(auth_users, "user_a")) as session:
            session.add(child)
            await session.flush()
            model = type(child)
            assert await session.get(model, child.id) is child
            assert await session.get(model, security_data[model][1]) is not None
    async with db.system_session() as session:
        store = await session.get(Store, security_data[Store][1])
        session.expunge(store)
    async with db.session(context(auth_users, "user_a")) as session:
        session.add(store)
        with pytest.raises(NotFound):
            await session.get(Store, store.id)


# Проверяет выдачу ID списка и групповые права при чтении списка, назначении и отвязке.
async def test_store_rules_link_checks_both_groups(raw_client, auth_headers, auth_users, security_data):
    group_a, group_b, _ = auth_users["groups"]
    own_list, foreign_list, _ = security_data[RulesList]
    store_path = f"/stores/{security_data[Store][0]}"
    data = {"address": "Updated own store", "group_id": group_a}
    link = {**data, "rules_list_id": foreign_list}
    headers_a = auth_headers("user_a")
    headers_b = auth_headers("user_b")
    headers_ab = auth_headers("user_ab")

    denied = await raw_client.post(
        "/rules-lists", json={"name": "Forbidden", "group_id": group_b}, headers=headers_a
    )
    assert denied.status_code == 403, denied.text
    assert (await raw_client.post("/stores", json=link, headers=headers_a)).status_code == 404
    assert (await raw_client.put(store_path, json=link, headers=headers_a)).status_code == 404
    assert (await raw_client.get(store_path, headers=headers_a)).json()["rules_list_id"] == own_list
    shared = await raw_client.put(store_path, json=link, headers=headers_ab)
    assert shared.status_code == 200, shared.text
    assert shared.json()["rules_list_id"] == foreign_list
    own_store = await raw_client.get(store_path, headers=headers_a)
    assert own_store.status_code == 200, own_store.text
    assert own_store.json()["rules_list_id"] == foreign_list
    stores = await raw_client.get("/stores", headers=headers_a)
    assert stores.status_code == 200, stores.text
    assert stores.json()["items"][0]["rules_list_id"] == foreign_list
    unchanged = await raw_client.put(store_path, json=data, headers=headers_a)
    assert unchanged.status_code == 200, unchanged.text
    assert unchanged.json()["rules_list_id"] == foreign_list
    for replacement in (None, own_list, foreign_list):
        denied = await raw_client.put(
            store_path, json={**data, "rules_list_id": replacement}, headers=headers_a
        )
        assert denied.status_code == 404, denied.text

    list_path = f"/rules-lists/{foreign_list}"
    assert (await raw_client.get(list_path, headers=headers_a)).status_code == 404
    assert (await raw_client.get(list_path, headers=headers_b)).status_code == 200
    added = await raw_client.post(f"{list_path}/rules", json={"rule": "New rule"}, headers=headers_b)
    assert added.status_code == 201, added.text
    assert (await raw_client.delete(list_path, headers=headers_b)).status_code == 404
    linked = await raw_client.get(store_path, headers=headers_ab)
    assert linked.json()["rules_list_id"] == foreign_list
    assert (await raw_client.delete(list_path, headers=headers_ab)).status_code == 204
    assert (await raw_client.get(store_path, headers=headers_ab)).json()["rules_list_id"] is None


# Проверяет доступ при разных загрузках связей и повторном использовании пула.
async def test_joinedload_lazyload_pool_reuse_and_nested_expiration(
    db, auth_users, security_data, raw_client, auth_headers
):
    async with db.session(context(auth_users, "user_a")) as session:
        loaded = (
            (await session.execute(select(StoreSelector).options(joinedload(StoreSelector.stores))))
            .unique()
            .scalars()
            .all()
        )
        assert [row.id for row in loaded] == security_data[StoreSelector][:1]
        lazy = await session.scalar(
            select(Sale).where(Sale.id == security_data[Sale][0]).options(lazyload(Sale.stores))
        )
        assert (
            await session.run_sync(lambda sync: [store.id for store in lazy.stores])
            == security_data[Store][:1]
        )
        rule = await session.get(Rule, security_data[Rule][0])
        session.expire(rule, ["rule"])
        assert await session.run_sync(lambda sync: rule.rule) == "Rule 0"
    for name, total in (
        ("user_a", 1),
        ("user_b", 1),
        ("user_empty", 0),
        ("operator.personal", 3),
        ("user_ab", 2),
        ("user_a", 1),
    ):
        response = await raw_client.get("/stores", headers=auth_headers(name))
        assert response.json()["total"] == total


# Проверяет admin-доступ к источникам и сохранение прежней ссылки на источник продажи.
async def test_import_metadata_is_admin_only_and_source_reference_can_be_preserved(
    db, auth_users, security_data, raw_client, auth_headers
):
    async with db.system_session() as session:
        source = ImportSource(filename="private.csv")
        session.add(source)
        await session.flush()
        sale = await session.get(Sale, security_data[Sale][0])
        sale.import_source_id = source.id
        await session.commit()
        source_id = source.id
    async with db.session(context(auth_users, "user_a")) as session:
        assert await session.get(ImportSource, source_id) is None
        assert list(await session.scalars(select(ImportSource.filename))) == []
    data = {
        "dt": "2026-10-01T00:00:00Z",
        "group_id": auth_users["groups"][0],
        "product_id": security_data[Product][0],
        "import_source_id": source_id,
        "stores": security_data[Store][:1],
    }
    response = await raw_client.put(
        f"/sales/{security_data[Sale][0]}", json=data, headers=auth_headers()
    )
    assert response.status_code == 200, response.text
    assert (await raw_client.post("/sales", json=data, headers=auth_headers())).status_code == 403


# Проверяет, что отзыв групп ждёт завершения активной транзакции пользователя.
async def test_admin_membership_revocation_waits_for_active_write_transaction(
    db, auth_users, security_data, monkeypatch
):
    actor = context(auth_users, "user_a")
    admin = context(auth_users, "operator.personal")
    target_pid = asyncio.Future()
    original = users._lock_actor

    # Запоминает PID соединения admin-операции для наблюдения блокировки PostgreSQL.
    async def record_pid(session, ctx):
        await original(session, ctx)
        target_pid.set_result(await session.scalar(text("SELECT pg_backend_pid()")))

    monkeypatch.setattr(users, "_lock_actor", record_pid)
    async with db.session(actor) as session:
        await lock_request_context(session)
        store = await session.get(Store, security_data[Store][0])
        store.address = "Committed before revocation"
        pending = asyncio.create_task(users.change_groups(db, admin, actor.user_id, []))
        try:
            pid = await asyncio.wait_for(target_pid, 5)
            for _ in range(100):
                async with db.system_session() as observer:
                    waiting = await observer.scalar(
                        text("SELECT wait_event_type FROM pg_stat_activity WHERE pid=:pid"),
                        {"pid": pid},
                    )
                if waiting == "Lock":
                    break
                await asyncio.sleep(0.01)
            assert waiting == "Lock" and not pending.done()
            await session.commit()
            result = await asyncio.wait_for(pending, 5)
            assert result.groups == []
        finally:
            await session.rollback()
            if not pending.done():
                pending.cancel()
            await asyncio.gather(pending, return_exceptions=True)


# Проверяет отказ записи со старым контекстом после отзыва групп и нового flush.
async def test_flush_after_commit_rechecks_revoked_membership(db, auth_users, security_data):
    actor = context(auth_users, "user_a")
    admin = context(auth_users, "operator.personal")
    async with db.session(actor) as session:
        store = await session.get(Store, security_data[Store][0])
        store.address = "Before revocation"
        await session.commit()
        await users.change_groups(db, admin, actor.user_id, [])
        store.address = "Denied after revocation"
        with pytest.raises(PermissionDenied):
            await session.commit()
    async with db.system_session() as session:
        store = await session.get(Store, security_data[Store][0])
        assert store.address == "Before revocation"
