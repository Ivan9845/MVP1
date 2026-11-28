# Собирает FastAPI-приложение, подключает маршруты, RabbitMQ, SSE и обработку ошибок.
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse

from app.auth.security import dummy_hash
from app.core.broker import create_broker, start_broker
from app.core.config import MainSettings
from app.core.db import Database
from app.db.errors import InvalidInput, PermissionDenied, UploadTooLarge
from app.logic.errors import Conflict, NotFound
from app.notifications.hub import NotificationHub
from app.routes.auth.login import router as auth_router
from app.routes.auth.users import router as users_router
from app.routes.import_.root import router as import_sources_router
from app.routes.notifications.root import router as notifications_router
from app.routes.products.root import router as products_router
from app.routes.products.tags import router as product_tags_router
from app.routes.products.tasks import router as product_tasks_router
from app.routes.sales.links import router as sale_links_router
from app.routes.sales.root import router as sales_router
from app.routes.sales.tags import router as sale_tags_router
from app.routes.sales.tasks import router as sale_tasks_router
from app.routes.salesmen.achievements import router as salesman_achievements_router
from app.routes.salesmen.root import router as salesmen_router
from app.routes.salesmen.tags import router as salesman_tags_router
from app.routes.salesmen.tasks import router as salesman_tasks_router
from app.routes.stores.root import router as stores_router
from app.routes.stores.rules import router as store_rules_router
from app.routes.stores.selector import router as selectors_router
from app.routes.stores.tags import router as store_tags_router
from app.routes.stores.tasks import router as store_tasks_router
from app.routes.tags.root import router as tags_router
from app.subscribers.task_results import register_results
from app.tasks.create import PublishUnavailable, TaskDispatcher

#111
# Создаёт FastAPI-приложение, подключает зависимости, маршруты и lifecycle ресурсов.
def create_app(
    settings: MainSettings | None = None, *, database: Database | None = None, broker=None
) -> FastAPI:
    settings = settings or MainSettings()
    database = database or Database(settings.database_url, schema=settings.database_schema)
    if settings.jwt_secret is None:
        raise ValueError("Set JWT_SECRET to a private value of at least 32 characters")
    broker = broker if broker is not None else create_broker(settings)
    hub = NotificationHub(settings.sse_queue_size)
    register_results(broker, database, hub, settings)

    # Запускает broker/subscriber и закрывает RabbitMQ, SSE и БД при остановке API.
    @asynccontextmanager
    async def lifespan(application: FastAPI):
        try:
            await dummy_hash()
            await start_broker(broker)
            yield
        finally:
            try:
                await broker.stop()
            finally:
                hub.close()
                await database.dispose()

    application = FastAPI(title=settings.app_name, version="0.5.0", lifespan=lifespan)
    application.state.database = database
    application.state.settings = settings
    application.state.broker = broker
    application.state.notification_hub = hub
    application.state.task_dispatcher = TaskDispatcher(
        database, broker, settings.rabbitmq_publish_timeout
    )

    # Возвращает 503 с ID сохранённой задачи и адресом её безопасного retry.
    @application.exception_handler(PublishUnavailable)
    async def publish_unavailable(request: Request, exc: PublishUnavailable):
        return JSONResponse(
            status_code=503,
            content={
                "detail": "Task saved, but delivery state could not be verified; inspect the task before retrying",
                "task_id": exc.task_id,
                "retry_url": exc.retry_url,
                **(
                    {"import_source_id": exc.import_source_id}
                    if exc.import_source_id is not None
                    else {}
                ),
            },
        )

    # Возвращает 422 с описанием ошибок полей без входных паролей и токенов.
    @application.exception_handler(RequestValidationError)
    async def validation_error(request: Request, exc: RequestValidationError):
        # Do not echo form/body secrets in validation responses or application logs.
        return JSONResponse(
            status_code=422,
            content={
                "detail": [
                    {key: error[key] for key in ("loc", "msg", "type")} for error in exc.errors()
                ]
            },
        )

    # Преобразует отказ в доступе в HTTP 403.
    @application.exception_handler(PermissionDenied)
    async def permission_denied(request: Request, exc: PermissionDenied):
        return JSONResponse(status_code=403, content={"detail": str(exc)})

    # Преобразует отсутствие доступной записи в HTTP 404.
    @application.exception_handler(NotFound)
    async def missing(request: Request, exc: NotFound):
        return JSONResponse(status_code=404, content={"detail": str(exc)})

    # Преобразует конфликт данных или состояния в HTTP 409.
    @application.exception_handler(Conflict)
    async def conflict(request: Request, exc: Conflict):
        return JSONResponse(status_code=409, content={"detail": str(exc)})

    # Преобразует ошибку прикладной проверки входных данных в HTTP 422.
    @application.exception_handler(InvalidInput)
    async def invalid_input(request: Request, exc: InvalidInput):
        return JSONResponse(status_code=422, content={"detail": str(exc)})

    # Возвращает HTTP 413 при превышении допустимого размера файла.
    @application.exception_handler(UploadTooLarge)
    async def upload_too_large(request: Request, exc: UploadTooLarge):
        return JSONResponse(status_code=413, content={"detail": str(exc)})

    # Возвращает простой статус работающего процесса API.
    @application.get("/health", tags=["health"])
    async def health():
        return {"status": "ok"}

    # Register the static /selector segment before the /{id} store routes.
    application.include_router(selectors_router)
    application.include_router(auth_router)
    application.include_router(users_router)
    application.include_router(notifications_router)
    for router in (
        store_tags_router,
        store_tasks_router,
        store_rules_router,
        product_tags_router,
        product_tasks_router,
        sale_tags_router,
        sale_tasks_router,
        sale_links_router,
        salesman_tags_router,
        salesman_tasks_router,
        salesman_achievements_router,
        products_router,
        sales_router,
        salesmen_router,
        tags_router,
        import_sources_router,
    ):
        application.include_router(router)
    application.include_router(stores_router)
    return application


app = create_app()
