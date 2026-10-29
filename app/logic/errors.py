# Предоставляет прикладным сценариям общие ошибки поиска и конфликтов данных.
from app.db.errors import Conflict, NotFound

__all__ = ["NotFound", "Conflict"]
