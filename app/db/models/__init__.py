# Собирает ORM-модели и таблицы связей для регистрации в SQLAlchemy и удобного импорта.
from app.db.models import associations
from app.db.models.achievement import Achievement
from app.db.models.base import Base
from app.db.models.demo_seed_run import DemoSeedRun
from app.db.models.group import Group
from app.db.models.import_source import ImportSource
from app.db.models.product import Product
from app.db.models.rules import Rule, RulesList
from app.db.models.sale import Sale
from app.db.models.salesman import Salesman
from app.db.models.store import Store, stores_store_selectors
from app.db.models.store_selector import StoreSelector
from app.db.models.tag import Tag
from app.db.models.task import Task
from app.db.models.user import User

__all__ = [
    "Base",
    "Group",
    "User",
    "Store",
    "StoreSelector",
    "Product",
    "Sale",
    "Salesman",
    "ImportSource",
    "RulesList",
    "Rule",
    "Achievement",
    "Tag",
    "Task",
    "DemoSeedRun",
    "stores_store_selectors",
    "associations",
]
