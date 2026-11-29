# Проверяет CRUD магазинов, фильтры, пагинацию, валидацию и OpenAPI.
import pytest


# Проверяет создание, получение и полное изменение магазина.
async def test_store_create_get_and_full_update(client, seeded):
    created = await client.post(
        "/stores", json={"address": "New address", "group_id": seeded["group_a"]}
    )
    assert created.status_code == 201, created.text
    store = created.json()
    assert store == {
        "id": store["id"],
        "address": "New address",
        "group_id": seeded["group_a"],
        "rules_list_id": None,
    }
    assert (await client.get(f"/stores/{store['id']}")).json() == store
    updated = await client.put(
        f"/stores/{store['id']}",
        json={"address": "Changed address", "group_id": seeded["group_b"]},
    )
    assert updated.status_code == 200, updated.text
    assert updated.json() == {**store, "address": "Changed address", "group_id": seeded["group_b"]}
    assert (await client.get(f"/stores/{store['id']}")).json() == updated.json()


# Проверяет значения пагинации по умолчанию и общее число магазинов.
async def test_store_list_default_and_page_totals(client, seeded):
    default = await client.get("/stores")
    assert default.status_code == 200, default.text
    assert default.json() == {
        "items": [
            {"id": store_id, "address": address, "group_id": seeded[group], "rules_list_id": None}
            for store_id, address, group in zip(
                seeded["stores"],
                ("Central", "North", "Eastern Central", "Southern Central"),
                ("group_a", "group_b", "group_b", "group_a"),
                strict=True,
            )
        ],
        "page_number": 1,
        "page_size": 20,
        "total": 4,
    }
    second = await client.get("/stores", params={"page_number": 2, "page_size": 2})
    assert second.status_code == 200, second.text
    assert [item["id"] for item in second.json()["items"]] == seeded["stores"][2:]
    assert {key: second.json()[key] for key in ("page_number", "page_size", "total")} == {
        "page_number": 2,
        "page_size": 2,
        "total": 4,
    }
    beyond = await client.get("/stores", params={"page_number": 8, "page_size": 2})
    assert beyond.json()["items"] == []
    assert beyond.json()["total"] == 4


# Проверяет массивы фильтров магазинов, регистр поиска и объединение условий.
async def test_store_array_filters_use_case_insensitive_search_or_and_combination(client, seeded):
    ids = seeded["stores"]
    addresses = await client.get(
        "/stores", params=[("filter_address[]", "Central"), ("filter_address[]", "North")]
    )
    assert addresses.status_code == 200, addresses.text
    assert [item["id"] for item in addresses.json()["items"]] == ids
    assert addresses.json()["total"] == 4
    narrowed = await client.get(
        "/stores",
        params=[
            ("filter_id[]", ids[0]),
            ("filter_id[]", ids[1]),
            ("filter_address[]", "Central"),
            ("filter_address[]", "absent"),
            ("page_size", 1),
        ],
    )
    assert narrowed.status_code == 200, narrowed.text
    assert [item["id"] for item in narrowed.json()["items"]] == [ids[0]]
    assert narrowed.json()["total"] == 1
    partial = await client.get("/stores", params={"filter_address[]": "cEnT"})
    assert [row["id"] for row in partial.json()["items"]] == [ids[0], ids[2], ids[3]]
    assert partial.json()["total"] == 3


# Проверяет объединение query-фильтров магазинов с разными написаниями ключей.
async def test_store_plain_filter_aliases_merge_with_bracket_arrays(client, seeded):
    response = await client.get(
        "/stores",
        params=[("filter_id[]", seeded["stores"][0]), ("filter_id", seeded["stores"][1])],
    )
    assert response.status_code == 200, response.text
    assert [item["id"] for item in response.json()["items"]] == seeded["stores"][:2]


# Проверяет сохранность магазина при неизвестной группе и ошибочном обновлении.
async def test_store_unknown_group_and_invalid_update_leave_data_unchanged(client, seeded):
    store_id = seeded["stores"][0]
    original = (await client.get(f"/stores/{store_id}")).json()
    unknown_group = 999999
    failed_create = await client.post(
        "/stores", json={"address": "Unknown group", "group_id": unknown_group}
    )
    assert failed_create.status_code == 404, failed_create.text
    assert (await client.get("/stores")).json()["total"] == 4
    failed_update = await client.put(
        f"/stores/{store_id}", json={"address": "Do not save", "group_id": unknown_group}
    )
    assert failed_update.status_code == 404, failed_update.text
    missing_field = await client.put(f"/stores/{store_id}", json={"address": "Partial"})
    assert missing_field.status_code == 422
    assert (await client.get(f"/stores/{store_id}")).json() == original
    assert (await client.get("/stores/999999")).status_code == 404
    assert (
        await client.put(
            "/stores/999999", json={"address": "Missing", "group_id": seeded["group_a"]}
        )
    ).status_code == 404


# Проверяет отклонение неверных тел запросов магазина.
@pytest.mark.parametrize(
    "body",
    [
        {"address": "   ", "group_id": 1},
        {"address": "Valid", "group_id": 0},
        {"address": "Valid", "group_id": "1"},
        {"address": "Valid", "group_id": True},
    ],
)
async def test_store_invalid_bodies_rejected(client, seeded, body):
    response = await client.post("/stores", json=body)
    assert response.status_code == 422, response.text


# Проверяет отклонение неверных query-параметров магазина.
@pytest.mark.parametrize(
    "params",
    [
        {"page_number": 0},
        {"page_size": 0},
        {"filter_id[]": "bad"},
    ],
)
async def test_store_invalid_query_rejected(client, seeded, params):
    response = await client.get("/stores", params=params)
    assert response.status_code == 422, response.text


# Проверяет ответы пустых списков и простой health endpoint.
async def test_empty_lists_and_liveness(client):
    assert (await client.get("/health")).json() == {"status": "ok"}
    assert (await client.get("/docs")).status_code == 200
    for path in ("/stores", "/stores/selector"):
        response = await client.get(path)
        assert response.status_code == 200, response.text
        assert response.json() == {"items": [], "page_number": 1, "page_size": 20, "total": 0}


# Проверяет актуальные маршруты и OAuth2-схему в OpenAPI.
def test_openapi_contains_only_current_stage_endpoints(app):
    contract = app.openapi()
    assert {
        "/health",
        "/stores",
        "/stores/{id}",
        "/stores/selector",
        "/stores/selector/{id}",
    } <= set(contract["paths"])
    assert "/import" in contract["paths"] and "/products" in contract["paths"]
    assert "/auth/login" in contract["paths"]
    for base in ("/stores", "/stores/selector"):
        assert set(contract["paths"][base]) == {"get", "post"}
        assert set(contract["paths"][base + "/{id}"]) == {"get", "put"}
    assert (
        contract["components"]["securitySchemes"]["OAuth2PasswordBearer"]["flows"]["password"][
            "tokenUrl"
        ]
        == "auth/login"
    )
