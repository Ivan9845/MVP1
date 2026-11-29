# Ограничивает ORM-чтение и запись правами пользователя и запрещает обходы доступа.
"""Fail-closed ORM scope. Engine connections and explicit system sessions are trusted.

Full collection replacement uses a narrow checked-ID read below because filtered
relationships cannot reveal whether they contain inaccessible existing members.
"""

from sqlalchemy import and_, delete, event, false, inspect, select, text, true
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.orm import Session, with_loader_criteria
from sqlalchemy.orm.attributes import NO_VALUE, QueryableAttribute
from sqlalchemy.sql import visitors
from sqlalchemy.sql.elements import ColumnClause, TextClause
from sqlalchemy.sql.selectable import Alias, Select, TableClause

from app.auth.permissions import AccessContext
from app.db.errors import NotFound, PermissionDenied
from app.db.models import (
    Achievement,
    Group,
    ImportSource,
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
    associations,
)

PROTECTED_MODELS = (Store, StoreSelector, Product, Sale, Salesman, RulesList, Task)
_LINK_READ = object()
_SCOPED_EXISTS = object()
_SYSTEM_TOKEN = object()
_INSERT_TAG_NAMES = object()
_LOCK_TAG_CATALOG = object()

_TAG_LINKS = (
    associations.stores_tags,
    associations.products_tags,
    associations.sales_tags,
    associations.salesmen_tags,
)
_DELETE_UNUSED_TAGS = (
    delete(Tag)
    .where(
        *(~select(table.c.tag_id).where(table.c.tag_id == Tag.id).exists() for table in _TAG_LINKS)
    )
    .execution_options(synchronize_session=False)
)


class ScopedSession(Session):
    # Запоминает исходный контекст прав и признак явно системной сессии.
    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self._access_context = self.info.get("access_context")
        self._access_system = self.info.get("_system_token") is _SYSTEM_TOKEN

    # Получает запись по ID и проверяет доступ даже при попадании объекта в кэш сессии.
    def get(self, *args, **kwargs):
        _scope(self)
        value = super().get(*args, **kwargs)
        if value is not None:
            _check_cached(self, value)
        return value

    # Получает обязательную запись по ID и проверяет доступ к загруженному объекту.
    def get_one(self, *args, **kwargs):
        _scope(self)
        value = super().get_one(*args, **kwargs)
        _check_cached(self, value)
        return value

    # Разрешает прямое SQL-соединение только явно системной сессии.
    def connection(self, *args, **kwargs):
        if not _scope(self)[1]:
            raise PermissionDenied("Direct SQL connections require an explicit system session")
        return super().connection(*args, **kwargs)

    # Разрешает массовое сохранение ORM-объектов только явно системной сессии.
    def bulk_save_objects(self, *args, **kwargs):
        if not _scope(self)[1]:
            raise PermissionDenied("Bulk operations require an explicit system session")
        return super().bulk_save_objects(*args, **kwargs)

    # Разрешает массовую вставку словарей только явно системной сессии.
    def bulk_insert_mappings(self, *args, **kwargs):
        if not _scope(self)[1]:
            raise PermissionDenied("Bulk operations require an explicit system session")
        return super().bulk_insert_mappings(*args, **kwargs)

    # Разрешает массовое обновление словарей только явно системной сессии.
    def bulk_update_mappings(self, *args, **kwargs):
        if not _scope(self)[1]:
            raise PermissionDenied("Bulk operations require an explicit system session")
        return super().bulk_update_mappings(*args, **kwargs)


# Проверяет, что контекст доступа сессии задан и не был подменён.
def _scope(session):
    context = session._access_context
    system = session._access_system
    if (
        session.info.get("access_context") is not context
        or (session.info.get("_system_token") is _SYSTEM_TOKEN) != system
    ):
        raise PermissionDenied("A session's access context cannot change")
    if session.info.get("system"):
        raise PermissionDenied("System mode requires Database.system_session()")
    if not system and not isinstance(context, AccessContext):
        raise PermissionDenied(
            "An authenticated access context or explicit system session is required"
        )
    return context, system


# Возвращает проверенный контекст пользователя из SQLAlchemy-сессии.
def session_context(session):
    return _scope(getattr(session, "sync_session", session))[0]


# Строит SQL-условие видимости модели для текущего пользователя.
def visible_clause(session, model):
    """Explicit scope for correlated EXISTS; ordinary ORM SELECT uses the event."""
    context, system = _scope(getattr(session, "sync_session", session))
    if system or context.is_admin:
        return true()
    groups = tuple(sorted(context.group_ids))
    if model in PROTECTED_MODELS:
        return model.group_id.in_(groups)
    if model is User:
        return User.id == context.user_id
    if model is ImportSource:
        return false()
    if model is Achievement:
        return Achievement.salesman.has(Salesman.group_id.in_(groups))
    if model is Rule:
        return Rule.rules_list.has(RulesList.group_id.in_(groups))
    return true()


# Проверяет наличие связанных записей с учётом их видимости пользователю.
def scoped_any(session, relationship, criterion=None):
    """A checked correlated EXISTS; bare relationship.any() is conservatively rejected.

    Loader criteria do not reliably scope comparator-generated EXISTS subqueries.
    This helper permits only expressions over the target's mapped attributes.
    """
    if getattr(relationship, "_of_type", None) is not None:
        raise PermissionDenied(
            "Use a plain relationship in scoped_any; aliases are supported in SELECT/JOIN"
        )
    target = relationship.property.mapper.class_
    if criterion is not None:
        for element in visitors.iterate(criterion):
            if isinstance(element, (TextClause, Select)):
                raise PermissionDenied("EXISTS criteria must use mapped target attributes")
            if isinstance(element, ColumnClause):
                mapper = element._annotations.get("parentmapper")
                if mapper is None or mapper.class_ is not target:
                    raise PermissionDenied("EXISTS criteria must use mapped target attributes")
    conditions = [visible_clause(session, target)]
    if criterion is not None:
        conditions.append(criterion)
    return relationship.any(and_(*conditions))._annotate({"_rls_exists": _SCOPED_EXISTS})


# Отклоняет SQL-конструкции, способные обойти проверки доступа.
def _check_statement(state):
    if not state.is_orm_statement or not state.is_select:
        raise PermissionDenied("Scoped sessions allow ORM SELECT and unit-of-work writes only")
    context, _ = _scope(state.session)
    known = {*PROTECTED_MODELS, Rule, Achievement, User, Group, Tag, ImportSource}
    if not context.is_admin and any(mapper.class_ not in known for mapper in state.all_mappers):
        raise PermissionDenied("This model has no registered read policy")
    if state.is_relationship_load:
        return  # ORM emits association tables internally; target rows are scoped.
    mapped_tables = {
        element._annotations["parentmapper"].local_table
        for element in visitors.iterate(state.statement)
        if element._annotations.get("parentmapper") is not None
    }
    mapped_aliases = {
        entity.selectable
        for element in visitors.iterate(state.statement)
        if (entity := element._annotations.get("parententity")) is not None
        and getattr(entity, "is_aliased_class", False)
    }
    relationship_joins = {}
    for select_node in visitors.iterate(state.statement):
        if isinstance(select_node, Select):
            for target, _, _, _ in select_node._setup_joins:
                if isinstance(target, QueryableAttribute):
                    relationship_joins[id(target.__clause_element__())] = getattr(
                        target, "_extra_criteria", ()
                    )
    pending = [state.statement]
    while pending:
        element = pending.pop()
        if id(element) in relationship_joins:
            pending.extend(relationship_joins[id(element)])
            continue
        if element._annotations.get("_rls_exists") is _SCOPED_EXISTS:
            continue
        if isinstance(element, QueryableAttribute):
            # Relationship joins contain ORM-generated unannotated secondary
            # columns. Extra caller-supplied criteria still undergo inspection.
            pending.extend(getattr(element, "_extra_criteria", ()))
            continue
        if isinstance(element, TextClause):
            raise PermissionDenied("Raw SQL fragments require a system session")
        if element._annotations.get("parentmapper") is not None or element._annotations.get(
            "_orm_adapt"
        ):
            continue
        if (
            isinstance(element, Select)
            and element._propagate_attrs.get("compile_state_plugin") != "orm"
        ):
            raise PermissionDenied("Core subqueries require a system session")
        if isinstance(element, Alias):
            if element in mapped_aliases:
                continue
            raise PermissionDenied("Core aliases require a system session")
        if isinstance(element, TableClause):
            if element in mapped_tables:
                continue
            raise PermissionDenied("Core tables require a system session")
        if isinstance(element, ColumnClause):
            if element.table is None and element.name == "*":
                continue
            raise PermissionDenied("Core columns require a system session")
        pending.extend(element.get_children())


# Добавляет ограничения по группам и родителям к обычным ORM-чтениям.
@event.listens_for(ScopedSession, "do_orm_execute")
def filter_reads(state):
    context, system = _scope(state.session)
    if system:
        return
    if state.execution_options.get("_checked_link_ids") is _LINK_READ:
        # Only _full_collection below constructs this internal, ID-only SELECT.
        if not state.is_select:
            raise PermissionDenied("The link check is read-only")
        return
    if state.execution_options.get("_insert_tag_names") is _INSERT_TAG_NAMES:
        # Only insert_tag_names constructs this name-only INSERT for an authorised record.
        if not state.is_insert or state.bind_mapper is None or state.bind_mapper.class_ is not Tag:
            raise PermissionDenied("This operation only inserts tag names")
        return
    if (
        isinstance(state.statement, TextClause)
        and state.execution_options.get("_lock_tag_catalog") is _LOCK_TAG_CATALOG
    ) or state.statement is _DELETE_UNUSED_TAGS:
        return
    _check_statement(state)
    if context.is_admin:
        return
    group_ids = tuple(sorted(context.group_ids))
    user_id = context.user_id
    statement = state.statement
    for model in PROTECTED_MODELS:
        statement = statement.options(
            with_loader_criteria(
                model, lambda cls: cls.group_id.in_(group_ids), include_aliases=True
            )
        )
    statement = statement.options(
        with_loader_criteria(User, lambda cls: cls.id == user_id, include_aliases=True),
        with_loader_criteria(Rule, visible_clause(state.session, Rule), include_aliases=True),
        with_loader_criteria(
            Achievement, visible_clause(state.session, Achievement), include_aliases=True
        ),
        with_loader_criteria(ImportSource, false(), include_aliases=True),
    )
    if state.is_column_load:
        # SQLAlchemy omits loader criteria for an expired-column refresh.
        statement = statement.where(visible_clause(state.session, state.bind_mapper.class_))
    state.statement = statement


# Проверяет доступ к уже загруженному ORM-объекту.
def _check_cached(session, value):
    context, system = _scope(session)
    if system or context.is_admin:
        return
    state = inspect(value)
    if isinstance(value, PROTECTED_MODELS):
        group_id = state.attrs.group_id.loaded_value
        if group_id is not NO_VALUE and group_id not in context.group_ids:
            raise NotFound("Record not found")
    if isinstance(value, User) and value.id != context.user_id:
        raise NotFound("User not found")
    if isinstance(value, ImportSource):
        raise NotFound("ImportSource not found")
    if isinstance(value, (Rule, Achievement)) and state.persistent:
        model = type(value)
        if session.scalar(select(model.id).where(model.id == value.id)) is None:
            raise NotFound("Record not found")


# Проверяет, что заменяемая коллекция не содержит скрытых связанных записей.
def _full_collection(session, parent, name, *, lock=False):
    context, system = _scope(session)
    if system or context.is_admin or inspect(parent).pending:
        return
    relation = inspect(type(parent)).relationships[name]
    target = relation.mapper.class_
    if target not in PROTECTED_MODELS and target not in (Rule, Achievement):
        return
    if relation.secondary is not None:
        parent_column = relation.synchronize_pairs[0][1]
        target_column = relation.secondary_synchronize_pairs[0][1]
        statement = select(target_column).where(parent_column == parent.id)
    else:
        parent_column, child_column = relation.local_remote_pairs[0]
        statement = select(target.__table__.c.id).where(
            child_column == getattr(parent, parent_column.key)
        )
    if lock:
        statement = statement.with_for_update()
    # This bypass can only return link IDs, after the parent was checked below.
    parent_model = type(parent)
    if session.scalar(select(parent_model.id).where(parent_model.id == parent.id)) is None:
        raise NotFound("Record not found")
    ids = set(session.scalars(statement.execution_options(_checked_link_ids=_LINK_READ)))
    if ids:
        visible = set(session.scalars(select(target.id).where(target.id.in_(ids))))
        if visible != ids:
            raise NotFound("The collection contains inaccessible records; replacement denied")


# Асинхронно проверяет доступ ко всем текущим связям перед полной заменой.
async def require_full_collection(session, parent, name):
    """Validate removals too, before replacing a filtered collection."""
    await session.run_sync(lambda sync: _full_collection(sync, parent, name))


# Блокирует строку пользователя и сверяет актуальные права с контекстом запроса.
async def lock_request_context(session):
    """Hold a user-row SHARE lock until commit; membership/admin writers lock it too."""
    from sqlalchemy.orm import selectinload

    context = session_context(session)
    user = await session.scalar(
        select(User)
        .where(User.id == context.user_id)
        .options(selectinload(User.groups))
        .with_for_update(read=True)
    )
    if user is None:
        raise PermissionDenied("User no longer exists")
    if (
        user.is_admin != context.is_admin
        or frozenset(group.id for group in user.groups) != context.group_ids
    ):
        raise PermissionDenied("Permissions changed; retry the request")
    return user


# Проверяет доступ к изменяемой записи в БД и блокирует её от конкурирующих изменений.
def _check_persistent(session, value):
    state = inspect(value)
    if not state.persistent:
        return
    model = type(value)
    if model in PROTECTED_MODELS or model in (Rule, Achievement):
        # A fresh scalar SELECT ignores identity-map values and locks the actual
        # database row before any UPDATE/DELETE, including group transfers.
        statement = select(model.id).where(model.id == value.id)
        if model is Rule:
            statement = statement.join(Rule.rules_list).with_for_update(of=(Rule, RulesList))
        elif model is Achievement:
            statement = statement.join(Achievement.salesman).with_for_update(
                of=(Achievement, Salesman)
            )
        else:
            statement = statement.with_for_update()
        if session.scalar(statement) is None:
            raise NotFound("Record not found")


# Создаёт теги для назначения доступной записи в той же транзакции.
async def insert_tag_names(session, parent, names: set[str]) -> None:
    parent_state = inspect(parent)
    if (
        type(parent) not in (Store, Product, Sale, Salesman)
        or not parent_state.persistent
        or parent_state.session is not session.sync_session
    ):
        raise PermissionDenied("Creating tags requires an existing accessible record")
    await session.run_sync(lambda sync: _check_persistent(sync, parent))
    statement = (
        insert(Tag)
        .values([{"name": name} for name in sorted(names)])
        .on_conflict_do_nothing(index_elements=[Tag.name])
        .execution_options(_insert_tag_names=_INSERT_TAG_NAMES)
    )
    await session.execute(statement)


# Сериализует изменение связей и очистку тегов, сохраняя возможность чтения.
async def lock_tag_catalog(session) -> None:
    bind = session.get_bind()
    preparer = bind.dialect.identifier_preparer
    names = [
        preparer.format_table(table, use_schema=False) for table in (Tag.__table__, *_TAG_LINKS)
    ]
    schema_map = bind.get_execution_options().get("schema_translate_map") or {}
    if schema := schema_map.get(None):
        names = [f"{preparer.quote_schema(schema)}.{name}" for name in names]
    statement = text(f"LOCK TABLE {', '.join(names)} IN SHARE ROW EXCLUSIVE MODE")
    await session.execute(statement.execution_options(_lock_tag_catalog=_LOCK_TAG_CATALOG))


# Удаляет теги, на которые больше не ссылается ни один объект.
async def delete_unused_tags(session) -> None:
    await session.execute(_DELETE_UNUSED_TAGS)


# Перечитывает права перед записью и отклоняет устаревший контекст пользователя.
def _lock_write_identity(session, context):
    # Recheck on every flush, including a new transaction after an earlier commit.
    # Select scalar columns so pending User objects are never overwritten.
    admin = session.scalar(
        select(User.is_admin).where(User.id == context.user_id).with_for_update(read=True)
    )
    memberships = frozenset(
        session.scalars(
            select(Group.id).select_from(User).join(User.groups).where(User.id == context.user_id)
        )
    )
    if admin is None or admin != context.is_admin or memberships != context.group_ids:
        raise PermissionDenied("Permissions changed; start a new authenticated request")


# Проверяет доступ к родительской записи, выбранной через FK или relationship.
def _parent(session, value, relation_name, parent_model, fk_name, *, optional=False):
    state = inspect(value).attrs[relation_name]
    if state.history.added:
        parent = state.history.added[0]
    else:
        id = getattr(value, fk_name)
        if id is None and optional:
            return
        parent = (
            session.get(parent_model, id, with_for_update={"read": True})
            if id is not None
            else None
        )
    if parent is None:
        if optional and getattr(value, fk_name) is None:
            return
        raise NotFound(f"{parent_model.__name__} not found")
    _check_cached(session, parent)


# Проверяет и блокирует новый список до блокировки магазина.
def _lock_store_rules_list(session, store):
    history = inspect(store).attrs.rules_list.history
    if history.added:
        parent = history.added[0]
        if parent is None or not inspect(parent).persistent:
            return
        list_id = parent.id
    else:
        list_id = store.rules_list_id
    if list_id is not None:
        statement = select(RulesList.id).where(RulesList.id == list_id).with_for_update(read=True)
        if session.scalar(statement) is None:
            raise NotFound("RulesList not found")


# Проверяет группу, родителей и изменённые связи перед сохранением ORM-объектов.
@event.listens_for(ScopedSession, "before_flush")
def filter_writes(session, flush_context, instances):
    context, system = _scope(session)
    if system:
        return
    _lock_write_identity(session, context)
    changed = set(session.new) | set(session.dirty) | set(session.deleted)
    for value in sorted(
        changed, key=lambda item: (type(item).__name__, inspect(item).identity or (0,))
    ):
        state = inspect(value)
        if isinstance(value, PROTECTED_MODELS):
            store_link_changed = isinstance(value, Store) and (
                state.attrs.rules_list.history.has_changes()
                or state.attrs.rules_list_id.history.has_changes()
            )
            if isinstance(value, Task):
                if value in session.new and (
                    value.created_by_user_id != context.user_id
                    or value.status != "created"
                    or value.result is not None
                    or value.error is not None
                ):
                    raise PermissionDenied(
                        "A task must be created by the authenticated user with status created"
                    )
                if state.persistent and any(
                    state.attrs[name].history.has_changes()
                    for name in (
                        "created_by_user_id",
                        "status",
                        "dt_published",
                        "publish_error",
                        "result",
                        "error",
                        "dt_create",
                        "dt_lastupdate",
                    )
                ):
                    raise PermissionDenied("Task execution state is managed by the task subsystem")
            if not context.is_admin and value.group_id not in context.group_ids:
                raise PermissionDenied("The requested group is not accessible")
            if store_link_changed and value not in session.deleted:
                _lock_store_rules_list(session, value)
            if not context.is_admin:
                _check_persistent(session, value)
                if store_link_changed and state.persistent:
                    old_list_id = session.scalar(
                        select(Store.rules_list_id).where(Store.id == value.id)
                    )
                    if old_list_id is not None and session.scalar(
                        select(RulesList.id).where(RulesList.id == old_list_id)
                    ) is None:
                        raise NotFound("RulesList not found")
                if isinstance(value, RulesList) and value in session.deleted:
                    _full_collection(session, value, "stores", lock=True)
        elif isinstance(value, (Rule, Achievement)):
            if not context.is_admin:
                _check_persistent(session, value)
        elif isinstance(value, User):
            raise PermissionDenied(
                "User and membership changes require the audited administration service"
            )
        elif isinstance(value, Group):
            if not context.is_admin:
                raise PermissionDenied("Only administrators may change users or groups")
        elif isinstance(value, (Tag, ImportSource)):
            scalar_changes = any(
                state.attrs[column.key].history.has_changes()
                for column in state.mapper.column_attrs
            )
            if not context.is_admin and (
                value in session.new or value in session.deleted or scalar_changes
            ):
                raise PermissionDenied("Only administrators may change this catalog")
        elif not context.is_admin:
            raise PermissionDenied("This model has no scoped write policy")
        if value in session.deleted:
            continue
        if isinstance(value, Rule):
            history = state.attrs.rules_list.history
            if history.added and history.added[0] is None and history.deleted:
                # Owned Rule removed by delete-orphan; old parent was checked.
                continue
        if isinstance(value, Product):
            _parent(
                session, value, "store_selector", StoreSelector, "store_selector_id", optional=True
            )
        elif isinstance(value, Salesman):
            _parent(
                session, value, "store_selector", StoreSelector, "store_selector_id", optional=True
            )
        elif isinstance(value, Sale):
            _parent(session, value, "product", Product, "product_id")
            if not context.is_admin:
                source_history = state.attrs.import_source_id.history
                if source_history.has_changes() and value.import_source_id is not None:
                    raise PermissionDenied("Only administrators may assign an import source")
        elif isinstance(value, Rule):
            _parent(session, value, "rules_list", RulesList, "rules_list_id")
        elif isinstance(value, Achievement):
            _parent(session, value, "salesman", Salesman, "salesman_id")
        for relationship in state.mapper.relationships:
            if isinstance(value, Store) and relationship.key == "rules_list":
                continue  # Both ends of this link are checked above.
            history = state.attrs[relationship.key].history
            for related in (*history.added, *history.deleted):
                if related is None:
                    continue
                _check_cached(session, related)
                if not context.is_admin and isinstance(related, PROTECTED_MODELS):
                    _check_persistent(session, related)
