# Описывает неизменяемые права пользователя и проверку административного доступа.
from dataclasses import dataclass

from app.db.errors import PermissionDenied


@dataclass(frozen=True, slots=True)
class AccessContext:
    user_id: int
    group_ids: frozenset[int]
    is_admin: bool = False

    # Закрепляет группы в неизменяемом frozenset, чтобы права нельзя было менять на месте.
    def __post_init__(self):
        object.__setattr__(self, "group_ids", frozenset(self.group_ids))


# Отклоняет действие, если у пользователя нет административных прав.
def require_admin(context: AccessContext) -> None:
    if not context.is_admin:
        raise PermissionDenied("Administrator access required")
