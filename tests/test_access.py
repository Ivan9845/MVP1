# Проверяет матрицу группового доступа и защиту ORM от обходов чтения и записи.
import asyncio
from datetime import UTC, datetime

import pytest
from sqlalchemy import delete, func, insert, literal_column, select, text, update
from sqlalchemy.orm import aliased, selectinload
from sqlalchemy.orm.exc import ObjectDeletedError

from app.auth.permissions import AccessContext
from app.db.access import PROTECTED_MODELS, scoped_any
from app.db.errors import NotFound, PermissionDenied
from app.db.models import (
    Achievement,
    Product,
    Rule,
    RulesList,
    Sale,
    Salesman,
    Store,
    StoreSelector,
    Tag,
    Task,
    User,
)
from app.tags import service as tag_service


# Создаёт защищённые записи трёх групп и их связи для матрицы доступа.
@pytest.fixture
async def security_data(db, auth_users):
    result = {model: [] for model in PROTECTED_MODELS}
    result[Rule] = []
    result[Achievement] = []
    async with db.system_session() as session:
        for index, group_id in enumerate(auth_users["groups"]):
            store = Store(address=f"Security store {index}", group_id=group_id, tags=[], tasks=[])
            session.add(store)
            await session.flush()
            selector = StoreSelector(
                name=f"Security selector {index}", group_id=group_id, stores=[store]
            )
            session.add(selector)
            await session.flush()
            product = Product(
                name=f"Product {chr(65 + index)}",
                group_id=group_id,
                store_selector_id=selector.id,
                tags=[],
                tasks=[],
            )
            salesman = Salesman(
                name=f"Salesman {index}",
                group_id=group_id,
                store_selector_id=selector.id,
                tags=[],
                tasks=[],
            )
            rules = RulesList(
                store_id=store.id, group_id=group_id, rules=[Rule(rule=f"Rule {index}")]
            )
            session.add_all([product, salesman, rules])
            await session.flush()
            sale = Sale(
                dt=datetime(2026, 10, index + 1, tzinfo=UTC),
                group_id=group_id,
                product_id=product.id,
                stores=[store],
                tags=[],
                tasks=[],
            )
            achievement = Achievement(salesman_id=salesman.id, description=f"Achievement {index}")
            session.add_all([sale, achievement])
            await session.flush()
            task = Task(
                type="run",
                status="created",
                group_id=group_id,
                stores=[store],
                products=[product],
                sales=[sale],
                salesmen=[salesman],
            )
            session.add(task)
            await session.flush()
            for model, item in (
                (Store, store),
                (StoreSelector, selector),
                (Product, product),
                (Salesman, salesman),
                (Sale, sale),
                (RulesList, rules),
                (Task, task),
                (Rule, rules.rules[0]),
                (Achievement, achievement),
            ):
                result[model].append(item.id)
        await session.commit()
    return result


# Строит ожидаемый контекст прав выбранного тестового пользователя.
def context(users, name):
    memberships = {
        "user_a": users["groups"][:1],
        "user_b": users["groups"][1:2],
        "user_ab": users["groups"][:2],
        "user_empty": [],
        "operator.personal": [],
    }
    return AccessContext(
        users["users"][name], frozenset(memberships[name]), name == "operator.personal"
    )


# Проверяет видимость всех защищённых моделей через SELECT, get, aliases и count.
@pytest.mark.parametrize(
    "name,indices",
    [
        ("user_a", [0]),
        ("user_b", [1]),
        ("user_ab", [0, 1]),
        ("user_empty", []),
        ("operator.personal", [0, 1, 2]),
    ],
)
async def test_read_matrix_all_models_plain_get_alias_and_count(
    db, auth_users, security_data, name, indices
):
    async with db.session(context(auth_users, name)) as session:
        for model in (*PROTECTED_MODELS, Rule, Achievement):
            expected = [security_data[model][i] for i in indices]
            assert list(await session.scalars(select(model.id).order_by(model.id))) == expected, (
                model.__name__
            )
            assert await session.scalar(select(func.count()).select_from(model)) == len(expected)
            alias = aliased(model)
            assert list(await session.scalars(select(alias.id).order_by(alias.id))) == expected
            for index, id in enumerate(security_data[model]):
                assert (await session.get(model, id) is not None) == (index in indices)


# Проверяет через HTTP списки, total, чужие ID и вложенные объекты для разных ролей.
@pytest.mark.parametrize(
    "name,indices",
    [
        ("user_a", [0]),
        ("user_b", [1]),
        ("user_ab", [0, 1]),
        ("user_empty", []),
        ("operator.personal", [0, 1, 2]),
    ],
)
async def test_http_read_matrix_total_filters_foreign_id_and_children(
    raw_client, auth_headers, security_data, name, indices
):
    for resource, model in (
        ("stores", Store),
        ("stores/selector", StoreSelector),
        ("products", Product),
        ("sales", Sale),
        ("salesmen", Salesman),
    ):
        page = await raw_client.get(
            "/" + resource, params={"page_size": 1}, headers=auth_headers(name)
        )
        assert page.status_code == 200, page.text
        assert page.json()["total"] == len(indices), (resource, page.text)
        expected = [security_data[model][i] for i in indices]
        assert [row["id"] for row in page.json()["items"]] == expected[:1]
        for index, id in enumerate(security_data[model]):
            response = await raw_client.get(f"/{resource}/{id}", headers=auth_headers(name))
            assert response.status_code == (200 if index in indices else 404), response.text
        filtered = await raw_client.get(
            "/" + resource,
            params=[("filter_id[]", id) for id in security_data[model]],
            headers=auth_headers(name),
        )
        assert [row["id"] for row in filtered.json()["items"]] == expected
    tasks = await raw_client.get("/stores/tasks", headers=auth_headers(name))
    assert tasks.status_code == 200 and tasks.json()["total"] == len(indices)
    for index, id in enumerate(security_data[Store]):
        response = await raw_client.get(f"/stores/{id}/rules", headers=auth_headers(name))
        assert response.status_code == (200 if index in indices else 404)
    for index, id in enumerate(security_data[Salesman]):
        response = await raw_client.get(f"/salesmen/{id}/achievements", headers=auth_headers(name))
        assert response.status_code == (200 if index in indices else 404)


# Проверяет групповые ограничения при JOIN, M:N, eager loading и чтении из кэша.
async def test_join_eager_many_to_many_and_identity_map_are_scoped(db, auth_users, security_data):
    async with db.system_session() as session:
        selector = await session.scalar(
            select(StoreSelector)
            .where(StoreSelector.id == security_data[StoreSelector][0])
            .options(selectinload(StoreSelector.stores))
        )
        selector.stores.append(await session.get(Store, security_data[Store][1]))
        await session.commit()
    async with db.session(context(auth_users, "user_a")) as session:
        assert (
            list(await session.scalars(select(Product.id).join(Product.store_selector)))
            == security_data[Product][:1]
        )
        alias = aliased(Store)
        assert (
            list(
                await session.scalars(
                    select(StoreSelector.id).join(StoreSelector.stores.of_type(alias))
                )
            )
            == security_data[StoreSelector][:1]
        )
        selector = await session.scalar(
            select(StoreSelector)
            .where(StoreSelector.id == security_data[StoreSelector][0])
            .options(selectinload(StoreSelector.stores))
        )
        assert [store.id for store in selector.stores] == security_data[Store][:1]
        own = await session.get(Store, security_data[Store][0])
        assert await session.get(Store, own.id) is own
        session.info["access_context"] = context(auth_users, "operator.personal")
        with pytest.raises(PermissionDenied):
            await session.get(Store, own.id)


# Проверяет, что обновление истёкших полей и устаревшие записи не обходят доступ.
async def test_expired_columns_and_stale_writes_do_not_escape_scope(db, auth_users, security_data):
    async with db.session(context(auth_users, "user_a")) as session:
        store = await session.get(Store, security_data[Store][0])
        async with db.system_session() as system:
            current = await system.get(Store, store.id)
            current.group_id = auth_users["groups"][1]
            current.address = "now private"
            await system.commit()
        session.expire(store, ["address"])
        with pytest.raises(ObjectDeletedError):
            await session.run_sync(lambda sync: store.address)
    async with db.system_session() as system:
        current = await system.get(Store, security_data[Store][0])
        current.group_id = auth_users["groups"][0]
        await system.commit()
    async with db.session(context(auth_users, "user_a")) as session:
        store = await session.get(Store, security_data[Store][0])
        async with db.system_session() as system:
            current = await system.get(Store, store.id)
            current.group_id = auth_users["groups"][1]
            await system.commit()
        store.address = "must not save"
        with pytest.raises(NotFound):
            await session.commit()


# Проверяет запрет raw SQL, Core, bulk и текстовых обходов в обычной сессии.
@pytest.mark.parametrize(
    "statement",
    [
        text("SELECT * FROM stores"),
        select(Store.__table__),
        select(Store, User.__table__.c.hash),
        select(Store).where(text("1=1")),
        select(Store, literal_column("(SELECT hash FROM users LIMIT 1)")),
        update(Store).values(address="bulk"),
        delete(Store),
        insert(Store).values(address="bulk", group_id=1),
        insert(Tag).values(name="Unattached tag"),
        select(Store).from_statement(text("SELECT * FROM stores")),
    ],
)
async def test_raw_core_bulk_and_text_bypasses_are_rejected(
    db, auth_users, security_data, statement
):
    async with db.session(context(auth_users, "user_a")) as session:
        with pytest.raises(PermissionDenied):
            await session.execute(statement)


# Проверяет отказ без контекста и при попытке подменить system-режим или открыть raw SQL.
async def test_no_context_fake_system_flags_direct_connection_and_legacy_bulk_fail_closed(
    db, auth_users, security_data
):
    for session in (db.session(), db.session_factory(info={"system": True})):
        async with session:
            with pytest.raises(PermissionDenied):
                await session.scalars(select(Store))
    async with db.session(context(auth_users, "user_a")) as session:
        with pytest.raises(PermissionDenied):
            await session.connection()
        with pytest.raises(PermissionDenied):
            await session.run_sync(
                lambda sync: sync.bulk_insert_mappings(
                    Store, [{"address": "bad", "group_id": auth_users["groups"][0]}]
                )
            )
        rows = await session.scalars(
            select(Store).execution_options(system=True, include_private=True)
        )
        assert [row.id for row in rows] == security_data[Store][:1]
    async with db.system_session() as session:
        assert await session.scalar(text("SELECT 1")) == 1
        assert await session.scalar(select(func.count()).select_from(Store)) == 3


# Проверяет, что EXISTS-фильтры и чтение тегов не раскрывают скрытые связи.
async def test_exists_filters_and_tag_reads_cannot_infer_hidden_links(
    raw_client, auth_headers, db, auth_users, security_data
):
    async with db.system_session() as session:
        first = await session.scalar(
            select(Task).where(Task.id == security_data[Task][0]).options(selectinload(Task.stores))
        )
        first.stores.append(await session.get(Store, security_data[Store][1]))
        own_tag, other_tag = Tag(name="Visible tag"), Tag(name="Hidden tag")
        a = await session.scalar(
            select(Product)
            .where(Product.id == security_data[Product][0])
            .options(selectinload(Product.tags))
        )
        b = await session.scalar(
            select(Product)
            .where(Product.id == security_data[Product][1])
            .options(selectinload(Product.tags))
        )
        a.tags = [own_tag]
        b.tags = [other_tag]
        await session.commit()
        visible_tag_id = own_tag.id
    own = f"/products/{security_data[Product][0]}/tags"
    other = f"/products/{security_data[Product][1]}/tags"
    response = await raw_client.get(own, headers=auth_headers())
    assert response.status_code == 200, response.text
    assert response.json() == [{"id": visible_tag_id, "name": "Visible tag"}]
    assert (await raw_client.get(other, headers=auth_headers())).status_code == 404
    catalog = await raw_client.get("/tags", headers=auth_headers())
    assert {tag["name"] for tag in catalog.json()["items"]} == {"Visible tag", "Hidden tag"}
    response = await raw_client.get(
        "/stores/tasks",
        params={"filter_store_id[]": security_data[Store][1]},
        headers=auth_headers(),
    )
    assert response.status_code == 200, response.text
    assert response.json()["total"] == 0
    async with db.session(context(auth_users, "user_a")) as session:
        with pytest.raises(PermissionDenied):
            await session.scalar(select(Tag).where(Tag.products.any()))
        assert [
            tag.id
            for tag in await session.scalars(select(Tag).where(scoped_any(session, Tag.products)))
        ] == [visible_tag_id]


# Проверяет создание тегов обычным пользователем только при доступе к объекту.
async def test_tag_assignment_by_name_requires_access_to_the_object(
    raw_client, auth_headers, security_data
):
    headers = auth_headers()
    own = f"/products/{security_data[Product][0]}/tags"
    other = f"/products/{security_data[Product][1]}/tags"
    added = await raw_client.post(own, json={"name": "Added by user"}, headers=headers)
    assert added.status_code == 200, added.text
    assert [tag["name"] for tag in added.json()] == ["Added by user"]
    replaced = await raw_client.put(own, json={"tags": ["Replaced by user"]}, headers=headers)
    assert replaced.status_code == 200, replaced.text
    assert [tag["name"] for tag in replaced.json()] == ["Replaced by user"]

    denied_add = await raw_client.post(other, json={"name": "Denied add"}, headers=headers)
    denied_replace = await raw_client.put(other, json={"tags": ["Denied replace"]}, headers=headers)
    assert denied_add.status_code == 404 and denied_replace.status_code == 404
    assert (await raw_client.get(own, headers=headers)).json() == replaced.json()
    assert (await raw_client.get(other, headers=auth_headers("user_b"))).json() == []
    catalog = await raw_client.get("/tags", headers=auth_headers("user_empty"))
    assert {tag["name"] for tag in catalog.json()["items"]} == {"Added by user", "Replaced by user"}


# Проверяет одновременное создание тега с одним именем для двух объектов.
async def test_parallel_tag_assignments_reuse_one_name(
    raw_client, auth_headers, security_data, monkeypatch
):
    barrier = asyncio.Barrier(2)
    insert_names = tag_service.insert_tag_names

    async def synchronized_insert(session, item, names):
        await barrier.wait()
        await insert_names(session, item, names)

    monkeypatch.setattr(tag_service, "insert_tag_names", synchronized_insert)
    own_store = f"/stores/{security_data[Store][0]}/tags"
    own_product = f"/products/{security_data[Product][0]}/tags"
    headers = auth_headers()
    added, replaced = await asyncio.wait_for(
        asyncio.gather(
            raw_client.post(own_store, json={"name": "Parallel tag"}, headers=headers),
            raw_client.put(own_product, json={"tags": ["Parallel tag"]}, headers=headers),
        ),
        timeout=10,
    )
    assert added.status_code == 200, added.text
    assert replaced.status_code == 200, replaced.text
    (tag,) = added.json()
    assert tag["name"] == "Parallel tag"
    assert replaced.json() == [tag]
    catalog = await raw_client.get("/tags", headers=headers)
    assert catalog.json()["items"] == [tag]


# Проверяет запись, смену группы и атомарный отказ при недоступной связи.
async def test_writes_group_transfer_and_forbidden_relationships_are_atomic(
    raw_client, auth_headers, auth_users, security_data
):
    group_a, group_b, group_c = auth_users["groups"]
    created = await raw_client.post(
        "/stores", json={"address": "Allowed", "group_id": group_a}, headers=auth_headers()
    )
    assert created.status_code == 201, created.text
    denied = await raw_client.post(
        "/stores", json={"address": "Denied", "group_id": group_b}, headers=auth_headers()
    )
    assert denied.status_code == 403, denied.text
    own = f"/stores/{security_data[Store][0]}"
    changed = await raw_client.put(
        own, json={"address": "Changed", "group_id": group_a}, headers=auth_headers()
    )
    assert changed.status_code == 200, changed.text
    denied = await raw_client.put(
        own, json={"address": "Must not save", "group_id": group_b}, headers=auth_headers()
    )
    assert denied.status_code == 403
    assert (await raw_client.get(own, headers=auth_headers())).json() == changed.json()
    assert (
        await raw_client.put(
            f"/stores/{security_data[Store][1]}",
            json={"address": "Denied", "group_id": group_a},
            headers=auth_headers(),
        )
    ).status_code == 404
    moved = await raw_client.put(
        own, json={"address": "Moved", "group_id": group_b}, headers=auth_headers("user_ab")
    )
    assert moved.status_code == 200, moved.text
    assert (await raw_client.get(own, headers=auth_headers())).status_code == 404
    assert (
        await raw_client.put(
            own,
            json={"address": "Admin move", "group_id": group_c},
            headers=auth_headers("operator.personal"),
        )
    ).status_code == 200
    selector = f"/stores/selector/{security_data[StoreSelector][1]}"
    original = (await raw_client.get(selector, headers=auth_headers("user_b"))).json()
    denied = await raw_client.put(
        selector,
        json={
            "name": "Must not save",
            "group_id": group_b,
            "stores": [security_data[Store][1], security_data[Store][2]],
        },
        headers=auth_headers("user_b"),
    )
    assert denied.status_code == 404, denied.text
    assert (await raw_client.get(selector, headers=auth_headers("user_b"))).json() == original
    sale = f"/sales/{security_data[Sale][0]}/stores"
    denied = await raw_client.put(
        sale, json={"stores": [security_data[Store][1]]}, headers=auth_headers()
    )
    assert denied.status_code == 404
    assert (
        await raw_client.post(f"{sale}/{security_data[Store][1]}", headers=auth_headers())
    ).status_code == 404
    assert (
        await raw_client.post(
            "/products",
            json={
                "name": "Hidden selector",
                "group_id": group_a,
                "store_selector_id": security_data[StoreSelector][1],
            },
            headers=auth_headers(),
        )
    ).status_code == 404


# Проверяет права admin для справочников, пользователей и группового членства.
async def test_catalogs_and_user_membership_require_admin(
    raw_client, auth_headers, auth_users, db, security_data
):
    assert (await raw_client.get("/tags", headers=auth_headers())).status_code == 200
    assert (
        await raw_client.post("/tags", json={"name": "New"}, headers=auth_headers())
    ).status_code == 403
    async with db.session(context(auth_users, "user_a")) as session:
        session.add(Tag(name="Unattached tag"))
        with pytest.raises(PermissionDenied):
            await session.flush()
    assert (await raw_client.get("/import", headers=auth_headers())).status_code == 403
    assert (
        await raw_client.post(
            "/import", files={"files": ("x.csv", b"id\n1", "text/csv")}, headers=auth_headers()
        )
    ).status_code == 403
    assert (
        await raw_client.put(
            f"/auth/users/{auth_users['users']['user_a']}/groups",
            json={"groups": auth_users["groups"]},
            headers=auth_headers(),
        )
    ).status_code == 403
    saved_headers = auth_headers()
    response = await raw_client.put(
        f"/auth/users/{auth_users['users']['user_a']}/groups",
        json={"groups": auth_users["groups"][1:2]},
        headers=auth_headers("operator.personal"),
    )
    assert response.status_code == 200, response.text
    page = await raw_client.get("/products", headers=saved_headers)
    assert [item["id"] for item in page.json()["items"]] == security_data[Product][1:2]


# Проверяет отказ полной замены коллекции, содержащей скрытые текущие связи.
async def test_hidden_existing_links_cannot_be_silently_left_by_full_replacement(
    raw_client, auth_headers, db, security_data
):
    async with db.system_session() as session:
        selector = await session.scalar(
            select(StoreSelector)
            .where(StoreSelector.id == security_data[StoreSelector][0])
            .options(selectinload(StoreSelector.stores))
        )
        selector.stores.append(await session.get(Store, security_data[Store][1]))
        await session.commit()
    own = await raw_client.get(
        f"/stores/selector/{security_data[StoreSelector][0]}", headers=auth_headers()
    )
    assert own.json()["stores"] == security_data[Store][:1]
    response = await raw_client.put(
        f"/stores/selector/{security_data[StoreSelector][0]}",
        json={"name": own.json()["name"], "group_id": own.json()["group_id"], "stores": []},
        headers=auth_headers(),
    )
    assert response.status_code == 404, response.text
    assert (
        await raw_client.get(
            f"/stores/selector/{security_data[StoreSelector][0]}",
            headers=auth_headers("operator.personal"),
        )
    ).json()["stores"] == security_data[Store][:2]


# Проверяет невозможность включить system-доступ через HTTP-параметры.
async def test_http_client_cannot_request_system_context(raw_client, auth_headers, security_data):
    headers = {**auth_headers(), "X-System": "true", "X-Is-Admin": "true", "X-Group-Ids": "1,2,3"}
    response = await raw_client.get(
        "/stores",
        params={"system": "true", "include_private": "true", "is_admin": "true"},
        headers=headers,
    )
    assert [row["id"] for row in response.json()["items"]] == security_data[Store][:1]
    assert (
        await raw_client.get("/stores", params={"token": headers["Authorization"]})
    ).status_code == 401
