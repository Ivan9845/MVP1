# Проверяет направления импортов, отсутствие циклов и роста запросов при пагинации.
import ast
from pathlib import Path

from sqlalchemy import event

ROOT = Path(__file__).resolve().parents[1] / "app"


# Извлекает локальные импорты из AST с учётом условных TYPE_CHECKING-блоков.
def imports(path, *, runtime=True):
    pending = [ast.parse(path.read_text(encoding="utf-8"))]
    result = set()
    while pending:
        node = pending.pop()
        if (
            runtime
            and isinstance(node, ast.If)
            and isinstance(node.test, ast.Name)
            and node.test.id == "TYPE_CHECKING"
        ):
            pending.extend(node.orelse)
            continue
        pending.extend(ast.iter_child_nodes(node))
        if isinstance(node, ast.Import):
            result.update(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.module:
            result.add(node.module)
            result.update(node.module + "." + alias.name for alias in node.names)
    return result


# Проверяет разрешённые направления импортов и отсутствие циклов между модулями.
def test_dependency_directions_and_no_runtime_import_cycles():
    modules = {}
    for path in ROOT.rglob("*.py"):
        parts = path.relative_to(ROOT.parent).with_suffix("").parts
        module = ".".join(parts[:-1] if parts[-1] == "__init__" else parts)
        modules[module] = path
        for target in imports(path, runtime=False):
            layer = parts[1] if len(parts) > 1 else ""
            if layer in {"db", "logic", "tags", "tasks"}:
                assert not target.startswith(("fastapi", "app.routes")), str(path)
            if layer in {"db", "tags", "tasks"}:
                assert not target.startswith("app.logic"), str(path)
            if layer == "routes":
                assert not target.startswith("app.db.models"), str(path)
    graph = {
        name: {target for target in imports(path) if target in modules and target != name}
        for name, path in modules.items()
    }
    visited = set()
    active = []

    # Обходит граф импортов и обнаруживает замкнутую цепочку зависимостей.
    def visit(name):
        assert name not in active, " -> ".join([*active, name])
        if name in visited:
            return
        active.append(name)
        for dependency in graph[name]:
            visit(dependency)
        active.pop()
        visited.add(name)

    for module in graph:
        visit(module)


# Проверяет, что увеличение страницы продаж не вызывает N+1 SQL-запросов.
async def test_sale_list_query_count_does_not_grow_with_number_of_records(client, seeded, db):
    product = (
        await client.post("/products", json={"name": "Coffee", "group_id": seeded["group_a"]})
    ).json()
    for _ in range(6):
        response = await client.post(
            "/sales",
            json={
                "dt": "2026-10-01T00:00:00Z",
                "group_id": seeded["group_a"],
                "product_id": product["id"],
                "stores": seeded["stores"][:2],
            },
        )
        assert response.status_code == 201
    statements = []

    # Запоминает SELECT-запросы для сравнения стоимости страниц разного размера.
    def record(connection, cursor, statement, parameters, context, executemany):
        if statement.lstrip().upper().startswith("SELECT"):
            statements.append(statement)

    event.listen(db.engine.sync_engine, "before_cursor_execute", record)
    try:
        assert (await client.get("/sales", params={"page_size": 1})).status_code == 200
        one = len(statements)
        statements.clear()
        assert (await client.get("/sales", params={"page_size": 20})).status_code == 200
        assert len(statements) == one and one >= 3
    finally:
        event.remove(db.engine.sync_engine, "before_cursor_execute", record)
