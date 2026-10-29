# Проверяет CRUD подборок магазинов, фильтры и атомарную замену состава.
import pytest


# Проверяет создание подборки и устранение повторяющихся ID магазинов.
async def test_selector_create_returns_store_ids_and_deduplicates(client, seeded):
    stores = seeded["stores"]
    response = await client.post(
        "/stores/selector",
        json={
            "name": "Custom",
            "group_id": seeded["group_a"],
            "stores": [stores[1], stores[0], stores[1]],
        },
    )
    assert response.status_code == 201, response.text
    selector = response.json()
    assert selector == {
        "id": selector["id"],
        "name": "Custom",
        "group_id": seeded["group_a"],
        "stores": stores[:2],
    }
    assert (await client.get(f"/stores/selector/{selector['id']}")).json() == selector
    # A selector may contain existing stores from different groups at this stage.
    assert (await client.get(f"/stores/{stores[1]}")).json()["group_id"] == seeded["group_b"]


# Проверяет полную замену состава подборки и очистку всех её связей.
async def test_selector_put_replaces_complete_membership_and_can_clear_it(client, seeded):
    selector_id = seeded["selectors"][0]
    response = await client.put(
        f"/stores/selector/{selector_id}",
        json={"name": "Replacement", "group_id": seeded["group_b"], "stores": seeded["stores"][2:]},
    )
    assert response.status_code == 200, response.text
    assert response.json() == {
        "id": selector_id,
        "name": "Replacement",
        "group_id": seeded["group_b"],
        "stores": seeded["stores"][2:],
    }
    cleared = await client.put(
        f"/stores/selector/{selector_id}",
        json={"name": "Empty", "group_id": seeded["group_a"], "stores": []},
    )
    assert cleared.status_code == 200, cleared.text
    assert cleared.json()["stores"] == []
    assert (await client.get(f"/stores/selector/{selector_id}")).json() == cleared.json()
    assert (await client.get("/stores")).json()["total"] == 4


# Проверяет маршрут подборок и его пагинацию.
async def test_selector_static_list_route_and_pagination(client, seeded):
    response = await client.get("/stores/selector")
    assert response.status_code == 200, response.text
    assert response.json()["page_number"] == 1
    assert response.json()["page_size"] == 20
    assert response.json()["total"] == 4
    assert [item["id"] for item in response.json()["items"]] == seeded["selectors"]
    page = await client.get("/stores/selector", params={"page_number": 2, "page_size": 2})
    assert page.status_code == 200, page.text
    assert [item["id"] for item in page.json()["items"]] == seeded["selectors"][2:]
    assert page.json()["total"] == 4
    assert page.json()["page_number"] == 2
    assert page.json()["page_size"] == 2
    beyond = await client.get("/stores/selector", params={"page_number": 5, "page_size": 2})
    assert beyond.json()["items"] == []
    assert beyond.json()["total"] == 4


# Проверяет массивы фильтров подборок, поиск и сочетание условий.
async def test_selector_array_filters_search_and_combination(client, seeded):
    ids = seeded["selectors"]
    named = await client.get(
        "/stores/selector", params=[("filter_name[]", "Daily"), ("filter_name[]", "Backup")]
    )
    assert named.status_code == 200, named.text
    assert [item["id"] for item in named.json()["items"]] == ids
    assert named.json()["total"] == 4
    combined = await client.get(
        "/stores/selector",
        params=[("filter_id[]", ids[0]), ("filter_id[]", ids[1]), ("filter_name[]", "Daily")],
    )
    assert combined.status_code == 200, combined.text
    assert [item["id"] for item in combined.json()["items"]] == [ids[0]]
    assert combined.json()["total"] == 1
    partial = await client.get("/stores/selector", params={"filter_name[]": "dAI"})
    assert [row["id"] for row in partial.json()["items"]] == [ids[0], ids[2], ids[3]]
    assert partial.json()["total"] == 3


# Проверяет query-фильтры подборок без квадратных скобок.
async def test_selector_plain_filter_aliases(client, seeded):
    response = await client.get(
        "/stores/selector", params=[("filter_name", "Daily"), ("filter_name[]", "Backup")]
    )
    assert response.status_code == 200, response.text
    assert [item["id"] for item in response.json()["items"]] == seeded["selectors"]


# Проверяет отсутствие частичного создания подборки при неизвестных связанных ID.
async def test_selector_unknown_related_store_or_group_does_not_create_partial_record(
    client, seeded
):
    for values in (
        {
            "name": "Invalid stores",
            "group_id": seeded["group_a"],
            "stores": [seeded["stores"][0], 999999],
        },
        {"name": "Invalid group", "group_id": 999999, "stores": [seeded["stores"][0]]},
    ):
        response = await client.post("/stores/selector", json=values)
        assert response.status_code == 404, response.text
        assert (await client.get("/stores/selector")).json()["total"] == 4


# Проверяет сохранность подборки и её связей при ошибочном PUT.
async def test_selector_invalid_put_preserves_name_group_and_existing_membership(client, seeded):
    path = f"/stores/selector/{seeded['selectors'][0]}"
    original = (await client.get(path)).json()
    for values in (
        {
            "name": "Do not save",
            "group_id": seeded["group_b"],
            "stores": [seeded["stores"][2], 999999],
        },
        {"name": "Do not save", "group_id": 999999, "stores": []},
    ):
        response = await client.put(path, json=values)
        assert response.status_code == 404, response.text
        assert (await client.get(path)).json() == original
    missing_stores = await client.put(path, json={"name": "Partial", "group_id": seeded["group_a"]})
    assert missing_stores.status_code == 422
    assert (await client.get(path)).json() == original
    assert (await client.get("/stores/selector/999999")).status_code == 404
    unknown = await client.put(
        "/stores/selector/999999",
        json={"name": "Missing", "group_id": seeded["group_a"], "stores": []},
    )
    assert unknown.status_code == 404, unknown.text


# Проверяет отклонение неверных тел запросов подборок.
@pytest.mark.parametrize(
    "body",
    [
        {"name": "Missing stores", "group_id": 1},
        {"name": "   ", "group_id": 1, "stores": []},
        {"name": "Invalid ID", "group_id": 1, "stores": [0]},
        {"name": "Invalid ID", "group_id": 1, "stores": ["1"]},
        {"name": "Invalid ID", "group_id": 1, "stores": [True]},
        {"name": "Invalid list", "group_id": 1, "stores": None},
    ],
)
async def test_selector_invalid_bodies_rejected(client, seeded, body):
    response = await client.post("/stores/selector", json=body)
    assert response.status_code == 422, response.text


# Проверяет отклонение неверных query-параметров подборок.
@pytest.mark.parametrize(
    "params",
    [
        {"page_number": 0},
        {"page_size": 0},
        {"filter_id[]": "bad"},
    ],
)
async def test_selector_invalid_query_rejected(client, seeded, params):
    response = await client.get("/stores/selector", params=params)
    assert response.status_code == 422, response.text
