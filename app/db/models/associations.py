# Описывает явные таблицы связей M:N для групп, продаж, тегов и задач.
"""Explicit association tables; deletes remove links, never the other endpoint."""

from sqlalchemy import Column, ForeignKey, Table

from app.db.models.base import Base

groups_users = Table(
    "groups_users",
    Base.metadata,
    Column("group_id", ForeignKey("groups.id", ondelete="CASCADE"), primary_key=True),
    Column("user_id", ForeignKey("users.id", ondelete="CASCADE"), primary_key=True, index=True),
)

sales_stores = Table(
    "sales_stores",
    Base.metadata,
    Column("sale_id", ForeignKey("sales.id", ondelete="CASCADE"), primary_key=True),
    Column("store_id", ForeignKey("stores.id", ondelete="CASCADE"), primary_key=True, index=True),
)

products_tags = Table(
    "products_tags",
    Base.metadata,
    Column("product_id", ForeignKey("products.id", ondelete="CASCADE"), primary_key=True),
    Column("tag_id", ForeignKey("tags.id", ondelete="CASCADE"), primary_key=True, index=True),
)

products_tasks = Table(
    "products_tasks",
    Base.metadata,
    Column("product_id", ForeignKey("products.id", ondelete="CASCADE"), primary_key=True),
    Column("task_id", ForeignKey("tasks.id", ondelete="CASCADE"), primary_key=True, index=True),
)

sales_tags = Table(
    "sales_tags",
    Base.metadata,
    Column("sale_id", ForeignKey("sales.id", ondelete="CASCADE"), primary_key=True),
    Column("tag_id", ForeignKey("tags.id", ondelete="CASCADE"), primary_key=True, index=True),
)

sales_tasks = Table(
    "sales_tasks",
    Base.metadata,
    Column("sale_id", ForeignKey("sales.id", ondelete="CASCADE"), primary_key=True),
    Column("task_id", ForeignKey("tasks.id", ondelete="CASCADE"), primary_key=True, index=True),
)

stores_tags = Table(
    "stores_tags",
    Base.metadata,
    Column("store_id", ForeignKey("stores.id", ondelete="CASCADE"), primary_key=True),
    Column("tag_id", ForeignKey("tags.id", ondelete="CASCADE"), primary_key=True, index=True),
)

stores_tasks = Table(
    "stores_tasks",
    Base.metadata,
    Column("store_id", ForeignKey("stores.id", ondelete="CASCADE"), primary_key=True),
    Column("task_id", ForeignKey("tasks.id", ondelete="CASCADE"), primary_key=True, index=True),
)

salesmen_tags = Table(
    "salesmen_tags",
    Base.metadata,
    Column("salesman_id", ForeignKey("salesmen.id", ondelete="CASCADE"), primary_key=True),
    Column("tag_id", ForeignKey("tags.id", ondelete="CASCADE"), primary_key=True, index=True),
)

salesmen_tasks = Table(
    "salesmen_tasks",
    Base.metadata,
    Column("salesman_id", ForeignKey("salesmen.id", ondelete="CASCADE"), primary_key=True),
    Column("task_id", ForeignKey("tasks.id", ondelete="CASCADE"), primary_key=True, index=True),
)
