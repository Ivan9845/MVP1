# Проверяет предметный CRUD, теги, задачи, правила, достижения и загрузку CSV.
from datetime import UTC, datetime

import pytest
from sqlalchemy import func, select

from app.db.models import (
    Achievement,
    ImportSource,
    Product,
    Rule,
    RulesList,
    Sale,
    Salesman,
    Tag,
    Task,
    associations,
)
from app.tasks.result import handle_result
from app.validate.task_messages import EchoResult, TaskResult


# Создаёт товар, продавца, продажу и источник для предметных CRUD-тестов.
@pytest.fixture
async def domain(db, seeded):
    async with db.system_session() as session:
        source = ImportSource(filename="source.csv", dt=datetime(2026, 10, 1, tzinfo=UTC))
        product = Product(
            name="Coffee", group_id=seeded["group_a"], store_selector_id=seeded["selectors"][0]
        )
        person = Salesman(
            name="Alice", group_id=seeded["group_a"], store_selector_id=seeded["selectors"][0]
        )
        session.add_all([source, product, person])
        await session.flush()
        sale = Sale(
            dt=datetime(2026, 9, 1, tzinfo=UTC),
            product_id=product.id,
            import_source_id=source.id,
            group_id=seeded["group_a"],
            stores=[],
        )
        session.add(sale)
        await session.commit()
        return {
            **seeded,
            "product": product.id,
            "salesman": person.id,
            "sale": sale.id,
            "source": source.id,
        }


# Проверяет создание, чтение, изменение и фильтры товаров и продавцов.
@pytest.mark.parametrize("resource", ["products", "salesmen"])
async def test_named_entities_create_get_update_and_filters(client, seeded, resource):
    for name in ("Northern Alpha", "Northern Beta", "South"):
        response = await client.post(
            f"/{resource}",
            json={
                "name": name,
                "group_id": seeded["group_a"],
                "store_selector_id": seeded["selectors"][0],
            },
        )
        assert response.status_code == 201, response.text
    page = await client.get(
        f"/{resource}",
        params=[
            ("filter_name[]", "nOrTh"),
            ("filter_store_selector_id[]", seeded["selectors"][0]),
            ("page_size", 1),
            ("page_number", 2),
        ],
    )
    assert page.status_code == 200, page.text
    assert page.json()["total"] == 2 and len(page.json()["items"]) == 1
    item = page.json()["items"][0]
    assert item["name"] == "Northern Beta"
    assert (await client.get(f"/{resource}/{item['id']}")).json() == item
    response = await client.put(
        f"/{resource}/{item['id']}",
        json={"name": "Updated", "group_id": seeded["group_b"], "store_selector_id": None},
    )
    assert response.status_code == 200, response.text
    assert response.json()["store_selector_id"] is None
    failed = await client.put(
        f"/{resource}/{item['id']}",
        json={
            "name": "Must not change",
            "group_id": seeded["group_a"],
            "store_selector_id": 999999,
        },
    )
    assert failed.status_code == 404
    assert (await client.get(f"/{resource}/{item['id']}")).json() == response.json()


# Проверяет глобальную уникальность полей при создании и обновлении объектов разных групп.
@pytest.mark.parametrize(
    "path,field,extra",
    [
        ("/products", "name", {}),
        ("/stores", "address", {}),
        ("/stores/selector", "name", {"stores": []}),
        ("/salesmen", "name", {}),
    ],
)
async def test_conflict_across_groups(client, seeded, path, field, extra):
    first = {**extra, field: "First value", "group_id": seeded["group_a"]}
    second = {**extra, field: "Second value", "group_id": seeded["group_b"]}
    assert (await client.post(path, json=first)).status_code == 201
    response = await client.post(path, json=second)
    assert response.status_code == 201
    duplicate = {**second, field: first[field]}
    assert (await client.post(path, json=duplicate)).status_code == 409
    url = f"{path}/{response.json()['id']}"
    assert (await client.put(url, json=duplicate)).status_code == 409
    assert (await client.get(url)).json() == response.json()


# Проверяет CRUD продаж, внешние ключи, фильтры и диапазон дат.
async def test_sales_crud_fk_filters_and_date_range(client, domain):
    data = {
        "dt": "2026-10-01T08:30:00Z",
        "group_id": domain["group_a"],
        "product_id": domain["product"],
        "import_source_id": domain["source"],
        "stores": domain["stores"][:2],
    }
    created = await client.post("/sales", json=data)
    assert created.status_code == 201, created.text
    item = created.json()
    assert item["stores"] == domain["stores"][:2]
    assert (await client.get(f"/sales/{item['id']}")).json() == item
    filtered = await client.get(
        "/sales",
        params=[
            ("filter_product_id[]", domain["product"]),
            ("filter_import_source_id[]", domain["source"]),
            ("filter_store_id[]", domain["stores"][0]),
            ("filter_store_id[]", domain["stores"][1]),
            ("dt_from", "2026-10-01T00:00:00Z"),
            ("dt_to", "2026-10-02T00:00:00Z"),
        ],
    )
    assert filtered.status_code == 200, filtered.text
    assert filtered.json()["total"] == 1
    assert [row["id"] for row in filtered.json()["items"]] == [item["id"]]
    updated = await client.put(
        f"/sales/{item['id']}", json={**data, "import_source_id": None, "stores": []}
    )
    assert updated.status_code == 200, updated.text
    assert updated.json()["stores"] == [] and updated.json()["import_source_id"] is None
    failed = await client.put(f"/sales/{item['id']}", json={**data, "product_id": 999999})
    assert failed.status_code == 404
    assert (await client.get(f"/sales/{item['id']}")).json() == updated.json()
    invalid_dt = await client.post("/sales", json={**data, "dt": "2026-10-01T08:30:00"})
    assert invalid_dt.status_code == 422


# Проверяет добавление магазина без дублей и атомарную замену магазинов продажи.
async def test_sale_store_links_add_idempotently_and_replace_atomically(client, domain, db):
    base = f"/sales/{domain['sale']}/stores"
    first, second = domain["stores"][:2]
    for _ in range(2):
        result = await client.post(f"{base}/{first}")
        assert result.status_code == 200, result.text
        assert [row["id"] for row in result.json()] == [first]
    replaced = await client.put(base, json={"stores": [second, second]})
    assert replaced.status_code == 200, replaced.text
    assert [row["id"] for row in replaced.json()] == [second]
    failed = await client.put(base, json={"stores": [first, 999999]})
    assert failed.status_code == 404
    assert [row["id"] for row in (await client.get(base)).json()] == [second]
    async with db.system_session() as session:
        assert (
            await session.scalar(select(func.count()).select_from(associations.sales_stores)) == 1
        )


# Проверяет замену набора тегов по имени для каждого ресурса.
@pytest.mark.parametrize(
    "resource,key",
    [("stores", "store"), ("products", "product"), ("sales", "sale"), ("salesmen", "salesman")],
)
async def test_all_resource_tags_replace_by_name(client, domain, db, resource, key):
    entity = domain["stores"][0] if key == "store" else domain[key]
    base = f"/{resource}/{entity}/tags"
    paths = (await client.get("/openapi.json")).json()["paths"]
    assert f"/{resource}/tags" not in paths
    assert f"/{resource}/{{id}}/tags/{{tag_id}}" not in paths
    assert set(paths[f"/{resource}/{{id}}/tags"]) == {"get", "put"}
    assert (await client.post(base, json={"name": "Removed operation"})).status_code == 405

    initial = await client.put(base, json={"tags": ["Priority"]})
    assert initial.status_code == 200, initial.text
    (priority,) = initial.json()
    assert isinstance(priority["id"], int) and priority["name"] == "Priority"
    repeated = await client.put(base, json={"tags": [" Priority "]})
    assert repeated.json() == [priority]

    replaced = await client.put(base, json={"tags": ["100% discount", "100% discount"]})
    assert replaced.status_code == 200, replaced.text
    (discount,) = replaced.json()
    assert isinstance(discount["id"], int) and discount["name"] == "100% discount"
    assert (await client.put(base, json={"tags": [discount["name"]]})).json() == [discount]
    for invalid_name in (discount["id"], "Invalid\x00name"):
        invalid = await client.put(base, json={"tags": ["Must not create", invalid_name]})
        assert invalid.status_code == 422
    assert (await client.get(base)).json() == [discount]
    async with db.system_session() as session:
        assert list(await session.scalars(select(Tag.name))) == ["100% discount"]
    assert (await client.put(base, json={"tags": []})).json() == []
    async with db.system_session() as session:
        assert list(await session.scalars(select(Tag.name))) == []


# Проверяет отсутствие публичного маршрута общего каталога тегов.
async def test_tag_catalog_route_is_absent(client):
    paths = (await client.get("/openapi.json")).json()["paths"]
    assert "/tags" not in paths
    assert (await client.get("/tags")).status_code == 404
    assert (await client.post("/tags", json={"name": "Priority"})).status_code == 404


# Проверяет создание и чтение задач всех ресурсов, фильтры и сохранённый результат.
@pytest.mark.parametrize(
    "resource,key",
    [("stores", "store"), ("products", "product"), ("sales", "sale"), ("salesmen", "salesman")],
)
async def test_all_task_resources_create_filter_and_fetch(client, domain, resource, key, db, app):
    entity = domain["stores"][0] if key == "store" else domain[key]
    data = {f"{key}_id": entity}
    if resource != "stores":
        data["type"] = "run"
    response = await client.post(f"/{resource}/tasks", json=data)
    assert response.status_code == 201, response.text
    item = response.json()
    assert item["status"] == "created" and item["group_id"] == domain["group_a"]
    assert item["dt_create"] <= item["dt_lastupdate"]
    assert item["created_by_user_id"] is not None and item["dt_published"] is not None
    assert item["type"] == data.get("type", "run")
    assert (await client.get(f"/{resource}/tasks/{item['id']}")).json() == item
    filters = [
        ("filter_id[]", item["id"]),
        ("filter_type[]", item["type"].lower()[:3]),
        ("filter_status[]", "created"),
        (f"filter_{key}_id[]", entity),
    ]
    page = await client.get(f"/{resource}/tasks", params=filters)
    assert page.status_code == 200, page.text
    assert page.json()["items"] == [item] and page.json()["total"] == 1
    unrelated = "products" if resource == "stores" else "stores"
    assert (await client.get(f"/{unrelated}/tasks/{item['id']}")).status_code == 404
    assert (
        await client.get(f"/{resource}/tasks", params={"filter_status[]": "running"})
    ).status_code == 422
    # Results remain readable without any SSE connection, for every task route.
    assert item["result"] is None and item["error"] is None
    await handle_result(
        db,
        app.state.notification_hub,
        TaskResult(
            task_id=item["id"], status="successful", result=EchoResult(message="Stored result")
        ),
    )
    completed = (await client.get(f"/{resource}/tasks/{item['id']}")).json()
    assert completed["result"] == {"message": "Stored result"} and completed["error"] is None
    assert completed["status"] == "successful"
    page = (await client.get(f"/{resource}/tasks", params={"filter_id[]": item["id"]})).json()
    assert page["items"] == [completed]


# Проверяет отдельные операции над списками, правилами и каскадное удаление в БД.
async def test_rules_list_lifecycle_and_cascade(client, seeded, db, app):
    data = {"name": "Inventory", "group_id": seeded["group_a"]}
    assert (await client.post("/rules-lists", json={"group_id": data["group_id"]})).status_code == 422
    created = await client.post("/rules-lists", json=data)
    assert created.status_code == 201, created.text
    saved = created.json()
    assert saved == {"id": saved["id"], **data, "rules": []}
    path = f"/rules-lists/{saved['id']}"
    other = (await client.post("/rules-lists", json={**data, "name": "Other"})).json()
    for text in ("Check stock", "Verify price"):
        added = await client.post(f"{path}/rules", json={"rule": text})
        assert added.status_code == 201, added.text
    read = (await client.get(path)).json()
    assert [item["rule"] for item in read["rules"]] == ["Check stock", "Verify price"]
    rule_id = read["rules"][0]["id"]
    assert (await client.delete(f"/rules-lists/{other['id']}/rules/{rule_id}")).status_code == 404
    assert (await client.delete(f"{path}/rules/{rule_id}")).status_code == 204
    assert (await client.get(path)).json()["rules"] == read["rules"][1:]
    assert (await client.delete(path)).status_code == 204
    assert (await client.get(path)).status_code == 404
    assert "/stores/{id}/rules" not in app.openapi()["paths"]
    async with db.system_session() as session:
        assert await session.get(RulesList, other["id"]) is not None
        assert await session.scalar(select(func.count()).select_from(Rule)) == 0


# Проверяет создание и чтение достижений через продавца-родителя.
async def test_achievements_are_children_of_salesman(client, domain, db):
    base = f"/salesmen/{domain['salesman']}/achievements"
    response = await client.post(base, json={"description": "Exceeded monthly target"})
    assert response.status_code == 201, response.text
    assert response.json()["salesman_id"] == domain["salesman"]
    assert (await client.get(base)).json() == [response.json()]
    assert (
        await client.post("/salesmen/999999/achievements", json={"description": "Missing"})
    ).status_code == 404
    async with db.system_session() as session:
        achievement = await session.get(Achievement, response.json()["id"])
        assert achievement.salesman_id == domain["salesman"]


# Проверяет максимальный размер страницы во всех списочных endpoints.
@pytest.mark.parametrize(
    "path",
    [
        "/stores",
        "/stores/selector",
        "/products",
        "/sales",
        "/salesmen",
        "/import",
        "/stores/tasks",
    ],
)
async def test_page_size_is_bounded(client, path):
    assert (await client.get(path, params={"page_size": 201})).status_code == 422


# Проверяет загрузку отдельных CSV, уникальные имена и пагинацию источников.
async def test_upload_csv_sources_and_pagination(client, app, db, seeded):
    rows = []
    for _ in range(2):
        response = await client.post(
            "/import",
            data={"type": "products", "group_id": seeded["group_a"]},
            files={"file": ("products.csv", b"name,group_id\nCoffee,1\n", "text/csv")},
        )
        assert response.status_code == 201, response.text
        source = await client.get(f"/import/{response.json()['import_source_id']}")
        rows.append(source.json())
    assert rows[0]["filename"] != rows[1]["filename"]
    assert {path.name for path in app.state.settings.upload_dir.iterdir()} == {
        row["filename"] for row in rows
    }
    page = await client.get("/import", params={"page_size": 1, "page_number": 2})
    assert page.json()["total"] == 2 and page.json()["items"] == rows[1:]
    async with db.system_session() as session:
        assert await session.scalar(select(func.count()).select_from(Sale)) == 0
        assert await session.scalar(select(func.count()).select_from(Task)) == 2


# Проверяет отказ неверным именам и пустым файлам без сохранения источника.
@pytest.mark.parametrize(
    "filename,body", [("../../escape.csv", b"id\n1"), ("bad.txt", b"data"), ("empty.csv", b"")]
)
async def test_upload_rejects_invalid_files_without_rows_or_files(
    client, app, seeded, filename, body
):
    response = await client.post(
        "/import",
        data={"type": "products", "group_id": seeded["group_a"]},
        files={"file": (filename, body, "text/csv")},
    )
    assert response.status_code == 422, response.text
    assert (await client.get("/import")).json()["total"] == 0
    assert not app.state.settings.upload_dir.exists() or not list(
        app.state.settings.upload_dir.iterdir()
    )


# Проверяет откат загрузки и удаление частичного файла при превышении размера.
async def test_upload_size_limit_rolls_back_entire_batch(client, app, seeded):
    app.state.settings.import_max_file_size_mb = 8 / (1024 * 1024)
    response = await client.post(
        "/import",
        data={"type": "products", "group_id": seeded["group_a"]},
        files={"file": ("large.csv", b"x" * 9, "text/csv")},
    )
    assert response.status_code == 413, response.text
    assert (await client.get("/import")).json()["total"] == 0
    assert not list(app.state.settings.upload_dir.iterdir())


# Проверяет общий список у магазинов, явную отвязку и очистку FK при удалении списка.
async def test_stores_can_share_a_rules_list(client, seeded):
    group_id = seeded["group_a"]
    created = await client.post("/rules-lists", json={"name": "Shared", "group_id": group_id})
    assert created.status_code == 201, created.text
    list_id = created.json()["id"]
    data = {"address": "Shared store", "group_id": group_id}
    first = await client.post("/stores", json={**data, "rules_list_id": list_id})
    assert first.status_code == 201, first.text
    first_path = f"/stores/{first.json()['id']}"
    second_path = f"/stores/{seeded['stores'][0]}"
    second_data = {"address": "Central", "group_id": group_id}
    second = await client.put(second_path, json={**second_data, "rules_list_id": list_id})
    assert second.status_code == 200, second.text
    assert first.json()["rules_list_id"] == second.json()["rules_list_id"] == list_id
    assert (await client.put(first_path, json=data)).json()["rules_list_id"] == list_id
    assert (await client.put(first_path, json={**data, "rules_list_id": None})).json()[
        "rules_list_id"
    ] is None
    assert (await client.get(second_path)).json()["rules_list_id"] == list_id
    assert (await client.delete(f"/rules-lists/{list_id}")).status_code == 204
    assert (await client.get(second_path)).json()["rules_list_id"] is None


# Проверяет неверный диапазон дат и отклонение устаревшего multi-upload запроса.
async def test_invalid_date_range_and_upload_batch_limit(client, app):
    response = await client.get(
        "/sales", params={"dt_from": "2026-10-02T00:00:00Z", "dt_to": "2026-10-01T00:00:00Z"}
    )
    assert response.status_code == 422
    response = await client.post(
        "/import",
        files=[("files", ("a.csv", b"a", "text/csv")), ("files", ("b.csv", b"b", "text/csv"))],
    )
    assert response.status_code == 422
    assert not app.state.settings.upload_dir.exists()
