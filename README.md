<!-- Объясняет устройство backend, настройку окружения, запуск API/workers и проверку сценариев. -->
# Backend MVP — этап 5

FastAPI, PostgreSQL, SQLAlchemy 2 async. Сохранены CRUD, теги, задачи в БД, правила, достижения и CSV-загрузка этапа 2. Добавлены OAuth2 Password Flow, JWT, Argon2 и backend access filter по группам. Добавлены RabbitMQ/FastStream, отдельные EchoWorker/ImportWorker и персональные SSE. LDAP, PostgreSQL RLS policies, jobs, outbox и legacy-генераторов нет. Frontend не менялся.

## Установка и запуск

Нужны Python 3.11+ и PostgreSQL 16. PowerShell из каталога проекта:

```powershell
if (-not (Test-Path .env)) { Copy-Item .env.example .env }
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -e ".[dev]"
docker compose up -d
```

Существующую .venv повторно создавать не нужно. Дождитесь healthy в `docker compose ps`. Без Docker создайте локальную БД mvp_dev самостоятельно. Заполните локальную `.env`:

```dotenv
DATABASE_URL=postgresql+asyncpg://mvp:mvp-local-only@localhost:5432/mvp_dev
JWT_SECRET=<случайный приватный ключ минимум 32 символа>
DEMO_ADMIN_PASSWORD=<приватный пароль администратора минимум 12 символов>
DEMO_PASSWORD=<приватный пароль остальных demo-пользователей минимум 12 символов>
RABBITMQ_URL=amqp://mvp:mvp-local-only@127.0.0.1:5672/
```

Значения в угловых скобках замените собственными секретами. Ключ можно создать локально командой `python -c "import secrets; print(secrets.token_urlsafe(48))"`. Не публикуйте вывод. `.env` исключена из Git; `.env.example` не содержит auth-секретов. Без JWT_SECRET API не запускается. DEMO-пароли нужны только seed; если seed не используется, удалите пустые DEMO_PASSWORD/DEMO_ADMIN_PASSWORD из .env. Пароли — 12..1024 символа.

```powershell
.\.venv\Scripts\python.exe -m scripts.create_schema
.\.venv\Scripts\python.exe -m scripts.seed_demo --seed 42
.\.venv\Scripts\python.exe -m uvicorn app.main:app --reload --workers 1 --host 127.0.0.1 --timeout-graceful-shutdown 10
```

Для отладки из VS Code запустите PostgreSQL и RabbitMQ командой `docker compose up -d`, затем выберите конфигурацию **FastAPI MVP1** и нажмите **F5**. [Конфигурация запуска](.vscode/launch.json)

Swagger: <http://127.0.0.1:8000/docs>. OpenAPI: <http://127.0.0.1:8000/openapi.json>. `GET /health` возвращает `{"status":"ok"}` — liveness процесса, не readiness БД.

`create_schema` работает с локальными базами `*_dev` и `*_test` при `ENVIRONMENT != production`. Команда создаёт отсутствующие таблицы и добавляет уникальные индексы к существующей dev-схеме. При обнаружении дублей обновление завершается ошибкой. DDL выполняется отдельно от запуска API.

[sql/schema.sql](sql/schema.sql) — полный DDL для новой пустой БД. [sql/stage3_auth_upgrade.sql](sql/stage3_auth_upgrade.sql) — проверка дубликатов и индекс users(name) для отдельного Alembic-проекта. Production-миграции здесь не запускаются; остальная бизнес-схема сохранена.

Контейнерный backend: `docker compose --profile app up -d --build`. Backend получает auth-настройки из .env. Команды внутри: `docker compose exec backend python -m scripts.create_schema` и `docker compose exec backend python -m scripts.seed_demo --seed 42`. Порты привязаны к localhost; PostgreSQL и загрузки сохраняются в volumes. `docker compose down` данные сохраняет.

## Настройки main и workers

Рабочие параметры вынесены в два файла:

- [app/config/main.toml](app/config/main.toml) — FastAPI, JWT TTL, SSE, загрузка CSV, result-subscriber и dev-admin login. Читается `MainSettings`; прежнее имя `Settings` остаётся его совместимым alias. Dev-скрипты используют этот же профиль.
- [app/config/workers.toml](app/config/workers.toml) — секция `[echo]` для `EchoWorkerSettings`, секция `[import]` для `ImportWorkerSettings`. Каждый worker валидирует только свою секцию; EchoWorker не загружает настройки БД, JWT и SSE.

`DATABASE_URL`, `RABBITMQ_URL`, `JWT_SECRET`, `DEMO_PASSWORD` и `DEMO_ADMIN_PASSWORD` задаются через окружение или `.env`. В TOML эти ключи запрещены. `.env.example` содержит подключения и места для секретов; приватная `.env` при обновлении не меняется. `DATABASE_SCHEMA` остаётся необязательной переменной окружения.

Приоритет от большего к меньшему: аргументы конструктора настроек → переменные процесса → `.env` → TOML → файлы секретов Pydantic → значения Python по умолчанию. Прежние имена переменных сохранены: например, `SSE_QUEUE_SIZE` переопределит `sse_queue_size` из `main.toml`. Если параметр уже задан в вашей старой `.env`, изменение TOML не повлияет на него, пока вы не уберёте соответствующее переопределение. Общие переменные, например `RABBITMQ_PREFETCH` или `IMPORT_MAX_FILE_SIZE_MB`, переопределяют этот параметр во всех процессах, которые его используют.

TOML ищутся относительно установленного модуля, независимо от рабочего каталога, и включаются в wheel и Docker-образ. `.env` и относительный `upload_dir` по-прежнему относятся к текущему рабочему каталогу. API и ImportWorker должны видеть один каталог файлов; по умолчанию оба используют `var/uploads`.

После изменения настроек перезапустите соответствующий процесс. Для локального запуска используются прежние команды `uvicorn app.main:app`, `python -m app.echo_worker`, `python -m app.import_worker`. В Compose TOML подключены как read-only файлы: после редактирования достаточно `docker compose --profile app restart backend echo-worker import-worker`, если контейнеры уже созданы с этими mounts. При первом переходе используйте `docker compose --profile app up -d --build`. Подключения к PostgreSQL/RabbitMQ и общий путь загрузок внутри контейнеров переопределяются окружением Compose.

## RabbitMQ, EchoWorker и SSE

**Один API-процесс и один event loop для FastAPI, result-subscriber и SSE.** Несколько Uvicorn workers и горизонтальное масштабирование не поддержаны. Result-subscriber запускается автоматически через lifespan API; отдельный FastStream CLI result-worker не нужен. EchoWorker запускается отдельным процессом.

```text
POST /{resource}/tasks → Task(created) + M:N → commit → tasks.echo
    → EchoWorker → tasks.results → subscriber в API
    → Task(successful/failed) → commit → NotificationHub → SSE инициатору
```

`docker compose up -d` запускает только PostgreSQL и RabbitMQ. Backend, echo-worker и import-worker находятся в compose profile app. Не запускайте одновременно локальный API и контейнерный backend с теми же очередями. RabbitMQ management UI: <http://127.0.0.1:15672>, локальные credentials mvp / mvp-local-only. Порты привязаны к localhost, данные RabbitMQ сохраняются в volume. Для другой среды задайте отдельные credentials и согласуйте их с RABBITMQ_URL.

После API запустите во **втором терминале** из каталога проекта:

```powershell
.\.venv\Scripts\python.exe -m app.echo_worker
```

Параметры RabbitMQ задаются отдельно в `main.toml` и каждой секции `workers.toml`: `rabbitmq_prefetch`, `rabbitmq_publish_timeout`, `rabbitmq_retry_delay`, `rabbitmq_graceful_timeout`. По умолчанию prefetch API и EchoWorker равен 10, ImportWorker — 1. Параметры SSE (`sse_queue_size = 100`, `sse_keepalive_seconds = 15.0`) находятся только в `main.toml`. URL подключения остаётся в `.env` как `RABBITMQ_URL`.

В контейнерах broker hostname переопределён на rabbitmq. EchoWorker не подключается к PostgreSQL и не вызывает HTTP routes. Он проверяет Pydantic-сообщение task_id/type/entity_type/entity_id, ждёт случайную задержку и публикует successful либо failed. Для воспроизводимого исхода задайте в `[echo]` файла `workers.toml` значения `echo_min_delay = 0`, `echo_max_delay = 0` и `echo_fail_rate = 0` (успех) либо `1` (ошибка). Максимальная задержка должна быть не меньше минимальной. Переменные `ECHO_MIN_DELAY`/`ECHO_MAX_DELAY`/`ECHO_FAIL_RATE` также поддерживаются как переопределения. Synthetic failure — обычный результат failed, а не причина повторять задание.

Очереди `tasks.echo`, `tasks.import` и `tasks.results` используют default exchange и сохраняются при перезапуске RabbitMQ. Сообщения persistent. Включены publisher confirms, mandatory и обработка возврата недоставляемых сообщений. Worker подтверждает задание после публикации результата, а API подтверждает результат после commit PostgreSQL. При ошибке сохранения результата API выполняет NACK с requeue после `RABBITMQ_RETRY_DELAY`. Некорректный JSON или payload отклоняется без requeue. Результат неизвестной задачи логируется по ID и подтверждается без изменения БД.

Схема для внешнего Alembic: [sql/stage4_tasks_upgrade.sql](sql/stage4_tasks_upgrade.sql). Добавлены nullable created_by_user_id → users.id (ON DELETE SET NULL), dt_published и publish_error. Association tables и три статуса не менялись. Старым/системным задачам инициатор не назначается задним числом, SSE для них не отправляется. Dev-only create_schema добавляет поля и индекс идемпотентно. Production-миграции здесь не выполняются. Перед ALTER TABLE остановите API и затем перезапустите: старые asyncpg prepared statements могут стать недействительными.

POST проверяет доступ к сущности, создаёт Task и M:N и фиксирует транзакцию **до ожидания RabbitMQ**. Инициатор берётся из текущей авторизации. Тип `run` поддерживает EchoWorker, остальные типы дают `422` до вставки. После подтверждения отправки сохраняется `dt_published`. При сбое API возвращает `503` с `task_id` и сохраняет безопасную диагностику в `publish_error`, если БД доступна. Состояние задачи можно проверить через GET. Чтобы запустить операцию ещё раз, клиент отправляет новый `POST /{resource}/tasks` и получает новый ID.

Result handler блокирует Task FOR UPDATE. Только created переходит в successful/failed; первый сохранённый результат выигрывает. В той же транзакции сохраняются result (JSONB NULL), error (TEXT NULL) и dt_lastupdate. Успех хранит result и error=null, ошибка — result=null и текст error. Повторный/конкурентный результат не меняет ни статус, ни payload, ни время и не создаёт второе SSE. GET /{resource}/tasks/{id} и списки задач возвращают result/error независимо от подключения и доставки SSE. publish_error — отдельная диагностика отправки, а не ошибка выполнения EchoWorker.

Для уже установленного этапа 4 подготовлен дополнительный [sql/stage4_task_results_upgrade.sql](sql/stage4_task_results_upgrade.sql): добавляет только result JSONB NULL и error TEXT NULL. created_by_user_id уже добавлен базовым stage4_tasks_upgrade.sql; если он ещё не применён, сначала примените базовую миграцию через существующий Alembic-проект. Старые завершённые задачи сохранят null в новых полях: исторический payload неизвестен. Dev-only create_schema добавляет новые колонки идемпотентно; API startup DDL не выполняет.

NotificationHub хранит dict[user_id, set[asyncio.Queue]]. Событие task.updated с task_id/status получает только инициатор, включая все его подключения. Admin автоматически не получает чужие события. При переполнении очереди SSE_QUEUE_SIZE удаляется самое старое событие; put_nowait не блокирует subscriber. Ошибка уведомления не откатывает commit и не заставляет повторять RMQ message.

GET /notifications/stream требует Bearer header; JWT в query string не поддерживается. При подключении проверяется актуальная личность; поток закрывается при exp токена, переподключение снова перечитывает права. Отзыв групп не перенаправляет события другим пользователям: они адресованы инициатору, обычный GET Task проверяет текущие группы. Keepalive — comments `: keepalive`, первая строка `: connected`. Отключение удаляет очередь. Shutdown останавливает broker/subscriber, закрывает hub и освобождает БД. Флаг --timeout-graceful-shutdown 10 ограничивает ожидание открытых SSE при остановке Uvicorn; незавершённые RMQ deliveries возвращаются брокеру при закрытии соединения.

Стандартный браузерный EventSource не позволяет задать произвольный заголовок Authorization: его constructor принимает URL и withCredentials, но не headers ([MDN](https://developer.mozilla.org/en-US/docs/Web/API/EventSource/EventSource)). withCredentials не подставляет Bearer JWT. Поэтому текущий endpoint проверяется через curl/httpx с Authorization header. Для будущего frontend понадобится клиент на fetch с чтением SSE-потока либо подходящая библиотека; JWT в URL не передаётся. Существующий frontend в этом этапе не меняется.

Новые модули: core/broker.py, echo_worker.py, tasks/create.py, tasks/result.py, publishers/tasks.py, subscribers/task_results.py, notifications/hub.py, notifications/sse.py, routes/notifications/root.py, validate/task_messages.py. Routes остаются тонкими: routes → tasks → db/publishers; subscriber → tasks → notifications. Обратных импортов нет.

### Полный цикл в Swagger и curl

1. Запустите инфраструктуру, API и EchoWorker. В /docs нажмите Authorize. Получение JWT через PowerShell описано ниже.
2. В отдельном терминале откройте поток:

```powershell
curl.exe -N -H "Authorization: Bearer <TOKEN>" http://127.0.0.1:8000/notifications/stream
```

3. В Swagger найдите доступный Store, выполните POST /stores/tasks с `{"store_id":<ID>,"type":"run"}`. Ответ содержит id/status/created_by_user_id/dt_published.
4. После случайной задержки получите:

```text
event: task.updated
data: {"task_id":123,"status":"successful"}
```

Возможен status=failed. GET /stores/tasks/123 возвращает финальный статус и обновлённое dt_lastupdate; другой пользователь события не получает. При нулевой задержке результат может сохраниться до возврата POST. Не помещайте JWT в URL, логи или репозиторий. Seeded tasks не публикуются автоматически — создайте новую задачу для проверки.

### Ограничения доставки

- PostgreSQL commit и RabbitMQ publish фиксируются отдельно. Авария между ними может оставить задачу в `created` без подтверждения. Клиент проверяет состояние по `dt_published` и `publish_error` и при необходимости создаёт новую задачу.
- После фактической доставки может потеряться confirm. EchoWorker может исполнить задание повторно, первый финальный результат принимается один раз. Будущим workers с реальными побочными эффектами нужна собственная идемпотентность.
- Авария между commit результата и SSE может потерять событие. Повтор результата его не воспроизводит; PostgreSQL — источник истины. SSE не имеет durable replay/Last-Event-ID, старые события после подключения не отправляются. Медленный/отключённый клиент сверяет состояние обычным GET.
- In-memory hub работает в одном API-процессе. При нескольких процессах RabbitMQ распределит результаты между ними, поэтому для персональной доставки SSE потребуется межпроцессный транспорт.
- При долгой ошибке БД сообщения повторяются с задержкой без лимита попыток/DLQ на этом этапе. В Task сохраняется первый финальный result/error; отдельной истории повторных сообщений нет. /health — liveness, не readiness зависимостей; недоступный RabbitMQ при старте вызывает ошибку startup.

Технические ссылки: [FastStream ACK](https://faststream.ag2.ai/latest/rabbit/ack/), [RabbitMQ confirms](https://www.rabbitmq.com/docs/confirms).

## Авторизация и Swagger

Без токена доступны только health, документация и POST /auth/login. В `/docs` нажмите **Authorize**, введите личный логин и пароль, оставьте client_id/client_secret пустыми. Swagger отправляет Bearer автоматически.

POST /auth/login принимает form username/password, возвращает access_token/token_type=bearer. GET /auth/me возвращает id/name/is_admin/groups, никогда hash. Пароли — Argon2 через pwdlib; хеширование и проверка выполняются в рабочем потоке. Неизвестный логин проверяется через dummy-хеш и получает тот же 401, что неверный пароль. Пароли и токены приложение не логирует; validation response не содержит входных секретов.

JWT подписан HS256 ключом JWT_SECRET из окружения/локальной .env, содержит sub=user_id, exp и iat. Роли и группы не принимаются из JWT: актуальные значения загружаются из БД на каждом запросе. Отсутствующий, неверный/просроченный JWT и удалённый пользователь дают 401. Отзыв admin/членства действует со следующего запроса с прежним токеном. Сброс пароля не отзывает ранее выданные JWT: они действуют до exp или смены ключа. Refresh/logout/token version пока нет.

Получение JWT без вывода токена в консоль:

```powershell
$credential = Get-Credential -UserName 'dev.operator'
$login = Invoke-RestMethod -Method Post 'http://127.0.0.1:8000/auth/login' -ContentType 'application/x-www-form-urlencoded' -Body @{
    username = $credential.UserName
    password = $credential.GetNetworkCredential().Password
}
$headers = @{ Authorization = "Bearer $($login.access_token)" }
Invoke-RestMethod 'http://127.0.0.1:8000/auth/me' -Headers $headers
Invoke-RestMethod 'http://127.0.0.1:8000/products?filter_name[]=coffee&page_size=5' -Headers $headers
```

Публичной регистрации нет. Дополнительный Auth API — только admin:

| Метод / URL | JSON |
| --- | --- |
| POST /auth/users | name, password, groups: [id], is_admin (default false) |
| PUT /auth/users/{id}/admin | {"is_admin":true} |
| PUT /auth/users/{id}/groups | {"groups":[1,2]} — полная замена |
| PUT /auth/users/{id}/password | {"password":"<новый приватный пароль>"} |

Администратор имеет личный аккаунт. Общие имена admin/administrator/root при создании запрещены. Обычный пользователь не может менять группы или is_admin. Admin-сценарии повторно проверяют текущую роль в БД и сериализуются advisory transaction lock. Снятие прав у последнего администратора даёт 409, включая параллельные запросы. JSON audit содержит actor_id, target_user_id, старое/новое значение, время и результат изменения admin. Это серверный лог, не постоянная audit-система; хранение настраивается отдельно.

## AccessContext и backend RLS

current_user по sub находит пользователя с актуальными группами в явно системной сессии. Создаётся immutable `AccessContext(user_id: int, group_ids: frozenset[int], is_admin: bool)`. Каждый доменный HTTP-запрос получает свою AsyncSession. Контекст принадлежит Session, а не pooled connection или глобальной переменной; сессии и ORM-объекты между запросами/пользователями переносить нельзя.

В начале доменного запроса User блокируется FOR SHARE и сверяется с контекстом. Изменения прав используют конфликтующую блокировку; перед каждым flush права перечитываются скалярными запросами. Устаревший контекст отклоняется.

Глобальный do_orm_execute применяет with_loader_criteria(include_aliases=True) к моделям:

**Store, StoreSelector, Product, Sale, Salesman, RulesList, Task.**

Обычный пользователь видит group_id только из своих групп. Пользователь без групп получает пустые списки с total=0. Admin видит все группы. Проверены SELECT, JOIN, mapped aliases, selectinload/joinedload/lazyload, get/identity map, refresh истёкших колонок и ORM-агрегаты. Чужой ID даёт 404. Доступ к Rule определяется группой RulesList, а к Achievement — группой Salesman.

При назначении тегов API проверяет доступ к объекту и создаёт недостающие теги в той же транзакции, что и связи. `GET /{resource}/{id}/tags` возвращает теги доступного объекта. `/import` и `ImportSource` доступны только администраторам. Обычный пользователь при `PUT` продажи может сохранить текущий `import_source_id` или сбросить его в `null`.

Запись проверяет исходную запись из БД под блокировкой, новый group_id и участвующие связанные объекты. Пользователь с A+B может связывать доступные объекты A и B. Недоступный/неизвестный ID отклоняет транзакцию целиком. Для полной замены защищённой коллекции сервис вызывает require_full_collection до мутаций: скрытые старые связи запрещают незаметную частичную замену. before_flush проверяет добавленные и удалённые объекты. Это применяется и к тегам, задачам, Rules и Achievements.

Новая защищённая модель: добавьте group_id/FK и тип в PROTECTED_MODELS в db/access.py, задайте проверки родителей/связей для before_flush, используйте request Session. Для дочерней модели без group_id явно добавьте read/write политику родителя. Дополните матрицу SELECT/get/alias/joins/load/count и негативные тесты записи/связей. Обычному пользователю новые типы без политики запрещены.

### Границы защиты и системный доступ

Это backend-level RLS, а не PostgreSQL RLS: policies на сервере БД нет. Защита действует в ScopedSession. Прикладной код должен получать `Database.session(context)` и использовать ORM.

- Raw SQL, Core SQL, bulk INSERT/UPDATE/DELETE, legacy bulk mappings и прямой session.connection() в scoped-сессиях запрещены, включая admin. Сессия без контекста отклоняет операции. Query/header/body не включают system mode; контекст живой сессии сменить нельзя.
- Для EXISTS по отношениям используется `scoped_any(session, Model.relationship, criterion)`: naked relationship.any(), Core-подзапросы и raw-фрагменты консервативно запрещены. Criterion использует mapped-поля целевого типа; of_type(alias) в helper не поддержан. Обычные aliases в SELECT/JOIN поддержаны. Новый сложный запрос требует отдельной проверенной функции и security-тестов.
- Полная замена защищённой коллекции требует require_full_collection до мутаций, поскольку ORM загружает только видимую часть. Это сделано для selector/stores и sale/stores. При удалении списка правил проверяется доступ ко всем связанным магазинам, поскольку PostgreSQL сбрасывает их `rules_list_id`.
- Явный `Database.system_session()` не фильтруется. Он используется доверенным auth/admin/bootstrap кодом. Raw/Core/bulk внутри требуют ручной проверки прав и границ данных. HTTP-клиент системную сессию получить не может; workers пока нет.
- Созданные отдельно Engine/Connection, обычный AsyncSession/Session, прямой драйвер и SQL в БД **не защищены** механизмом. Не создавайте их в routes/logic. DB credentials дают прямой доступ владельцу. Это не sandbox против произвольного Python-кода: приватные токены обхода и внутренние ORM-атрибуты доступны доверенному коду процесса.
- Уже прочитанные Python-атрибуты или выданный ответ нельзя стереть последующим отзывом прав. Не переносите ORM-сущности между запросами. Активная транзакция заканчивается под блокировками; новый flush со старым контекстом отклоняется.

```python
async with database.system_session() as session:
    # Явная доверенная операция: права и границы данных проверяет вызывающий код.
    ...
```

### Личный dev admin

После create_schema, если seed не нужен:

```powershell
.\.venv\Scripts\python.exe -m scripts.create_dev_admin --name ivan.petrov
```

Команда разрешена только локально для *_dev/*_test и не production. Пароль берётся из DEMO_ADMIN_PASSWORD либо скрытого ввода; не передавайте его аргументом CLI. Для существующего dev-admin добавьте --reset-password; обычный существующий аккаунт команда не повышает. Остальных пользователей создаёт admin через /auth/users.

## Структура

```text
app/
  main.py                 # сборка, HTTP-ошибки
  config/                 # main.toml и workers.toml: параметры процессов
  core/                   # загрузка настроек, async engine/session, RabbitMQ
  auth/                   # security, current_user, permissions, user admin-сценарии
  db/models/              # 13 предметных моделей + явные association tables
  db/access.py            # ORM access filter и проверки записи
  db/queries.py           # FK/commit/текстовые фильтры
  validate/               # Pydantic DTO
  logic/                  # предметные SQL-сценарии
  tags/service.py         # справочник и связи тегов
  tasks/                  # чтение, создание/повторная отправка, сохранение результата
  routes/                 # auth, stores, products, sales, salesmen, tags, import_
scripts/                  # create_schema, seed_demo, create_dev_admin
sql/                      # полный DDL и handoff для внешнего Alembic
tests/                    # изолированные PostgreSQL-тесты
```

Направление: routes → logic/tags/tasks → db; auth определяет личность, db/access применяет политику. Нижние слои не импортируют routes. Routes тонкие, SQL находится в сервисах. Runtime-циклы и слои проверяются тестом. Generic repositories и DI-контейнеров нет.

## БД и API

Связи включают groups/users (M:N), stores/selectors (M:N), product→sales (1:N), sale/stores (M:N), nullable selector у Product/Salesman, Salesman→Achievement и ImportSource→Sale. Один `RulesList` может быть назначен нескольким магазинам. `stores.rules_list_id` допускает `NULL`. При удалении списка PostgreSQL удаляет его правила каскадно и отвязывает магазины. Теги и задачи связаны M:N с Product/Sale/Store/Salesman. Прямых Product→Store и Store↔Salesman нет. Все даты имеют тип `timestamptz`. У задач три статуса — `created`, `failed`, `successful`. Составные PK связей защищают от дублей. В схеме 25 таблиц, включая 13 предметных, 11 таблиц связей и `demo_seed_runs`.

Для существующей БД выполните перенос одной транзакцией во внешнем Alembic-проекте между остановкой старого API и запуском нового. Скрипт присваивает существующим спискам случайные имена. Если у магазина несколько списков одной группы, он связывается со списком с наименьшим ID. Туда переносятся правила с сохранением ID, остальные записи списков сохраняются пустыми. Если списки принадлежат разным группам, миграция останавливается для ручного выбора группы. Для новой БД достаточно команды `scripts.create_schema`. [SQL переноса списков правил](sql/rules_lists_upgrade.sql)

Поля `tags.name`, `stores.address`, `users.name`, `groups.name`, `salesmen.name` и `store_selectors.name` уникальны во всей соответствующей таблице, включая записи из разных групп. Сравнение учитывает регистр. При конфликте создания или обновления через API возвращается `409`. [SQL для внешнего Alembic](sql/catalog_uniqueness.sql)

| Методы | URL |
| --- | --- |
| GET, POST | /stores, /stores/selector, /products, /sales, /salesmen |
| GET, PUT | /stores/{id}, /stores/selector/{id}, /products/{id}, /sales/{id}, /salesmen/{id} |
| GET, PUT | /{resource}/{id}/tags |
| GET, POST | /{resource}/tasks |
| GET | /{resource}/tasks/{id} |
| GET | /notifications/stream (Bearer SSE) |
| GET, POST | /rules-lists |
| GET, DELETE | /rules-lists/{id} |
| POST | /rules-lists/{id}/rules |
| DELETE | /rules-lists/{id}/rules/{rule_id} |
| GET, PUT | /sales/{id}/stores |
| POST | /sales/{id}/stores/{store_id} |
| GET, POST | /salesmen/{id}/achievements |
| GET, POST | /import (admin) |
| GET | /import/{id} (source + Task, admin) |

resource — stores/products/sales/salesmen. Контракты полностью доступны в Swagger.

Списки: `{"items":[],"page_number":1,"page_size":20,"total":0}`. page_number>=1, 1<=page_size<=200, defaults 1/20; id ASC. Total учитывает access filter до пагинации. Массивы query: filter_id[]=1&filter_id[]=2 либо filter_id=1&filter_id=2; формы объединяются. Внутри массива OR, между фильтрами AND; текст ищется как подстрока без учёта регистра, % и _ — обычные символы.

| Ресурс | Фильтры-массивы |
| --- | --- |
| stores | filter_id, filter_address |
| selectors | filter_id, filter_name |
| products, salesmen | filter_id, filter_name, filter_group_id, filter_store_selector_id |
| sales | filter_id, filter_group_id, filter_product_id, filter_import_source_id, filter_store_id, filter_dt |
| tags | filter_id, filter_name |
| tasks | filter_id, filter_type, filter_status, соответствующий filter_store_id/product_id/sale_id/salesman_id |

Sales поддерживает включительные dt_from/dt_to; даты требуют timezone. Несколько магазинов не дублируют Sale/total.

POST/PUT Store принимают `address`, `group_id` и необязательный `rules_list_id`. При PUT пропуск `rules_list_id` сохраняет назначение, явный `null` отвязывает список. Чтение магазинов возвращает `rules_list_id` только для доступного списка. Selector принимает `name`, `group_id`, `stores[]`. Product/Salesman принимают `name`, `group_id` и nullable `store_selector_id`. Sale принимает `dt`, `group_id`, `product_id`, nullable `import_source_id` и `stores[]`. PUT требует обязательные поля, пропуск `store_selector_id` или `import_source_id` сбрасывает `null`, пропуск `Sale.stores` даёт `[]`, `Selector.stores` обязателен. Дубли ID сворачиваются, неизвестный/чужой ID — 404, недоступная новая группа — 403, неверное тело — 422, конфликт — 409.

`PUT /{resource}/{id}/tags` принимает `{"tags":["VIP","Срочно"]}` и полностью заменяет набор тегов объекта. Запрос создаёт недостающие теги, сохраняет связи и удаляет теги, у которых больше нет связей с магазинами, товарами, продажами или продавцами. Все изменения выполняются одной транзакцией. Ответ содержит текущий список с `id` и `name`. Пустой список `{"tags":[]}` снимает все теги с объекта. `PUT /sales/{id}/stores` принимает `{"stores":[1,2]}` с ID магазинов. Пустой список магазинов очищает связи продажи.

Task POST: {"store_id":1,"type":"run"} либо product_id/sale_id/salesman_id. Для Store type default run; Task получает group_id родителя, status=created и UTC-время. Task и связь сохраняются атомарно, затем публикуется сообщение. Поддержан только run; другой type даёт 422 до создания записи. created_by_user_id назначается из авторизации, клиентское поле запрещено. Achievement POST принимает description.

`POST /rules-lists` создаёт список по `{"name":"Inventory","group_id":1}`. `GET /rules-lists` возвращает доступные списки с полями `id`, `name`, `group_id`. `GET /rules-lists/{id}` дополнительно возвращает `rules` с полями `id` и `rule`. Чтобы добавить правило, передайте `{"rule":"Check stock"}` в `POST /rules-lists/{id}/rules`. Операции DELETE возвращают `204`.

## CSV ImportWorker — этап 5

POST /import теперь принимает **один** CSV: multipart-поля type=products, group_id и file. Это замена прежнему metadata-only контракту files[]. GET /import сохраняет пагинацию; GET /import/{id} возвращает источник и вложенный Task со status/result/error/dt_published/publish_error. Все import endpoints по-прежнему требуют admin. Frontend не меняется.

```text
POST /import → UUID.csv + ImportSource + Task(import_products, created)
    → PostgreSQL commit → tasks.import → отдельный ImportWorker
    → чтение/валидация порциями → bulk INSERT Products + imported_at → commit
    → tasks.results → общий subscriber API → Task result/error → SSE инициатору
```

### Запуск трёх процессов

После установки `pip install -e ".[dev]"` запустите инфраструктуру `docker compose up -d`. Остановите старые API/workers перед обновлением схемы, затем выполните dev-only `python -m scripts.create_schema`. API startup не применяет DDL. Запускайте из каталога проекта в трёх терминалах:

```powershell
# Терминал 1: один API + общий result-subscriber + SSE
.\.venv\Scripts\python.exe -m uvicorn app.main:app --reload --workers 1 --timeout-graceful-shutdown 10
```

```powershell
# Терминал 2: EchoWorker
.\.venv\Scripts\python.exe -m app.echo_worker
```

```powershell
# Терминал 3: ImportWorker
.\.venv\Scripts\python.exe -m app.import_worker
```

Контейнерный вариант: `docker compose --profile app up -d --build`. API и ImportWorker используют один uploads_data volume по пути /code/var/uploads. Не запускайте второй API с теми же очередями. Для локальных процессов UPLOAD_DIR должен указывать на один каталог; если рабочие каталоги различаются, используйте абсолютный путь. Файлы не выдаются через static endpoint.

В `app/config/workers.toml`:

```toml
[import]
upload_dir = "var/uploads"
import_batch_size = 1000
import_max_file_size_mb = 200
```

API имеет собственные `upload_dir` и `import_max_file_size_mb` в `main.toml`. Согласуйте каталог и лимит с `[import]`, чтобы API и worker обрабатывали одни и те же файлы; по умолчанию лимиты равны 200 MiB. Размер считается в MiB (1024×1024 байт); прежние MAX_UPLOAD_BYTES/MAX_UPLOAD_FILES заменены новым контрактом. Batch size: 1..5000. Общие RabbitMQ/SSE/JWT настройки описаны выше. DATABASE_SCHEMA — необязательное доверенное окружение для уже созданной PostgreSQL-схемы; по умолчанию используется public. В интеграционных тестах оно связывает отдельный процесс worker с уникальной test_<uuid> схемой. HTTP не может выбирать схему или системный контекст.

### Формат и пример загрузки

Пример: [examples/products.csv](examples/products.csv). Замените group_id и store_selector_id на существующие ID из API:

```csv
name,group_id,store_selector_id
Coffee,1,2
Tea,1,2
Milk,2,5
```

name и group_id обязательны. store_selector_id можно убрать из заголовка либо оставить пустым — сохраняется SQL NULL. UTF-8 и UTF-8 BOM поддержаны; разделитель — запятая, кавычки стандартные CSV. Пустые строки и строки из пустых полей пропускаются. Пустой файл отвергается при загрузке, файл без строк продуктов завершается failed. Заголовки должны быть уникальными; неизвестные столбцы и лишние значения строки отклоняются. name — 1..255 символов без NUL, ID — положительные PostgreSQL INTEGER. FK проверяются порциями с блокировками от конкурентного удаления. Ошибки содержат номер физической строки, без значений ячеек, SQL и путей. Физическая строка ограничена 4096 символами, чтобы даже повреждённый однострочный файл не загружался целиком в память.

**group_id multipart задаёт группу Task. group_id каждой CSV-строки задаёт группу Product.** Администратор может импортировать несколько групп одним файлом; селектор должен существовать, межгрупповые связи разрешены так же, как в обычном admin CRUD. Worker действует в явном системном контексте по уже принятому admin заданию; фиктивного admin и HTTP-запросов worker нет. Последующий отзыв роли не отменяет ранее принятую задачу.

Авторизуйтесь способом из раздела Auth, затем откройте SSE до загрузки:

```powershell
curl.exe -N -H "Authorization: Bearer <TOKEN>" http://127.0.0.1:8000/notifications/stream
```

В другом терминале загрузите CSV (подставьте токен и существующую группу Task):

```powershell
curl.exe -H "Authorization: Bearer <TOKEN>" -F "type=products" -F "group_id=1" -F "file=@examples/products.csv" http://127.0.0.1:8000/import
```

Пример ответа — `{"task_id":123,"import_source_id":45,"status":"created"}`. API копирует байты порциями по 64 KiB и фиксирует `ImportSource` и `Task` одной транзакцией до отправки в RabbitMQ. Worker разбирает CSV отдельно. При сбое публикации API возвращает `503` с `task_id` и `import_source_id`. Исходник и файл сохраняются. Для нового запуска клиент снова отправляет `POST /import` с файлом.

Проверка без SSE:

```powershell
curl.exe -H "Authorization: Bearer <TOKEN>" http://127.0.0.1:8000/import/45
curl.exe -H "Authorization: Bearer <TOKEN>" "http://127.0.0.1:8000/import?page_number=1&page_size=20"
```

При успехе source.row_count равен числу строк, imported_at заполнен, task.status=successful, task.result=`{"import_source_id":45,"imported_rows":3}`, task.error=null. При ошибке source.row_count=0, imported_at=null, Task failed с понятным error. SSE сообщает только `task.updated` с task_id/status только инициатору, данные результата доступны через GET независимо от доставки. При очень маленьком файле финальный статус может появиться ещё до возврата POST.

### Транзакции, повторы и диагностика

ImportWorker читает CSV в своём процессе, формирует не более IMPORT_BATCH_SIZE записей и выполняет параметризованный SQLAlchemy bulk INSERT. Чтение выполняется порциями в рабочем потоке, а не в API; весь файл и все Products в ORM identity map не хранятся. Все порции и маркер imported_at/row_count фиксируются **одним commit**. Ошибка в любой строке откатывает весь файл; ранее существующие Products не удаляются и не меняются.

ImportSource блокируется FOR UPDATE на всё время транзакции. Конкурентная обработка одного источника ждёт эту блокировку. После успешного commit повторная доставка читает imported_at/row_count и снова публикует успешный результат, без чтения файла и без повторных Products. Worker ACK исходного сообщения выполняется только после confirm результата. Повторный результат существующий subscriber обрабатывает идемпотентно, без повторного SSE.

При ошибке CSV или технической ошибке импорта worker публикует `failed`. Текст внутреннего исключения в результат не попадает. При потере подтверждения commit обработчик результата проверяет `imported_at` под блокировкой и завершает уже зафиксированный импорт как `successful`. Неизвестный тип сообщения или несоответствие источника и задачи отклоняются без requeue.

При сбое публикации результата worker возвращает исходное сообщение в очередь с задержкой. Повторную доставку выполняет RabbitMQ. У ImportWorker `prefetch=1`.

Одна большая транзакция увеличивает время блокировок и объём WAL, при ошибке требует полного отката. Staging/chunk commits не реализованы. PostgreSQL commit и RabbitMQ publish по-прежнему не атомарны; outbox отсутствует. Падение API после записи файла может оставить orphan-файл; автоматической очистки/сканирования нет. Успешные и неуспешные исходники сохраняются, не редактируйте их на месте: исправленный CSV загружается новой задачей. Один API-процесс и ограничения EventSource/SSE из предыдущего раздела сохраняются.

### Схема и изменения кода

[sql/stage5_imports_upgrade.sql](sql/stage5_imports_upgrade.sql) — handoff для отдельного Alembic: type, nullable task_id FK с уникальным индексом, imported_at, row_count NOT NULL DEFAULT 0 и CHECK row_count>=0. Нового Alembic-проекта нет, production здесь не мигрируется. Старые metadata-only источники сохраняются с type/task_id/imported_at=null, row_count=0; автоматических заданий по ним нет. Dev create_schema обновляет схему идемпотентно. Полный DDL для пустой БД — sql/schema.sql.

`products.name` и `import_sources.filename` уникальны во всей таблице. `filename` хранит имя, сгенерированное сервером для файла. Конфликт имени товара в CRUD даёт `409`. Если CSV содержит имя, уже встречающееся в файле или БД, импорт завершается с `failed` и откатывается целиком. Dev-команда `create_schema` добавляет индексы при обновлении. Для внешнего Alembic подготовлен SQL, который проверяет существующие дубли до изменения индексов. [Миграция уникальности](sql/product_and_import_source_uniqueness.sql)

Новые файлы: import_worker.py, imports/csv_reader.py, imports/products.py, sql/stage5_imports_upgrade.sql, examples/products.csv, tests/test_imports.py, tests/test_import_integration.py. Обновлены import routes/logic/DTO/model, task publisher/dispatcher/result messages/subscriber policy, config/db/main, create_schema, Docker Compose, .env.example и прежние upload-тесты. Направления зависимостей сохранены; общего importer framework нет. Для будущего Sale добавляется отдельная функция imports/sales.py и явный dispatch с новым контрактом.

Проверки этапа 5:

```powershell
.\.venv\Scripts\python.exe -m pytest tests/test_imports.py
.\.venv\Scripts\python.exe -m pytest tests/test_import_integration.py
```

Первый набор проверяет 2505 строк, размер порций и число commit, BOM, кавычки, пустые строки, внешние ключи, откат при ошибках и дублях и повторную доставку после commit. Интеграционный набор проверяет работу ImportWorker с RabbitMQ и PostgreSQL, чтение результата через API и уведомление через SSE в отдельном тестовом vhost.

## Dev seed

`python -m scripts.seed_demo --seed 42` использует Faker/Random с seed и приватные DEMO-пароли из окружения/.env. Новые хеши Argon2 с индивидуальными солями. Личный admin — DEMO_ADMIN_NAME (default dev.operator); общий admin не создаётся.

| Логин | Доступ |
| --- | --- |
| dev.operator (либо DEMO_ADMIN_NAME) | is_admin=true, все группы |
| user_a | A |
| user_b | B |
| user_ab | A+B |
| user_empty | нет групп |

Есть именованные записи A/B/C каждого защищённого типа, Rule/Achievement и связи. A/B/C — реальные первые три demo-группы; ID не предполагаются равными 1/2/3. На чистой БД: groups6, users20, stores43, selectors15, products103, sources15, sales503, salesmen33, lists33, rules103, achievements83, tags26, tasks103. Дополнительные пользовательские данные не удаляются.

Базовый набор и auth-дополнение имеют отдельные demo_seed_runs markers и транзакции под advisory lock. Существующий stage2 seed сохраняется, stage3 дополняется один раз; повтор не меняет пароли или данные. Коллизии имён auth-профилей останавливают заполнение, не перезаписывают аккаунты. Старые stage2 scrypt-хеши со старым публичным demo-паролем вход не разрешают: admin должен явно сбросить пароль через Auth API. Для другого набора используйте новую dev/test БД. Remote/production и имена без _dev/_test запрещены; автоматической очистки нет.

## Тесты

Нужна отдельная PostgreSQL DB с суффиксом _test:

```powershell
docker compose exec postgres createdb -U mvp mvp_test
$env:TEST_DATABASE_URL = 'postgresql+asyncpg://mvp:mvp-local-only@127.0.0.1:5432/mvp_test'
docker compose exec rabbitmq rabbitmqctl add_vhost mvp_test
docker compose exec rabbitmq rabbitmqctl set_permissions -p mvp_test mvp '.*' '.*' '.*'
$env:TEST_RABBITMQ_URL = 'amqp://mvp:mvp-local-only@127.0.0.1:5672/mvp_test'
.\.venv\Scripts\python.exe -m pytest
.\.venv\Scripts\python.exe -m ruff check .
```

Повторный createdb не нужен. Без TEST_DATABASE_URL запуск завершается ошибкой. Каждый тест создаёт уникальную схему test_<uuid>, затем удаляет только её; общие данные не меняются. JWT-ключ и пароли тестов искусственные, demo-БД не требуется.

Только security-набор:

```powershell
.\.venv\Scripts\python.exe -m pytest tests/test_auth.py tests/test_auth_edges.py tests/test_access.py tests/test_security_edges.py
```

Проверяются прежний CRUD, seed/DDL, auth/Swagger/401, роли и отзыв с прежним JWT, защита последнего admin при конкуренции, audit, матрица A/B/A+B/empty/admin, SELECT/get/identity map/aliases/JOIN/eager/lazy/refresh/count, M:N и вложенные ресурсы, чужие группы и связи, атомарный отказ замен, raw/Core/bulk запреты, stale context, разделение pooled sessions и невозможность HTTP-system mode.

Для полного pytest также требуется настоящий RabbitMQ, отдельный disposable vhost с суффиксом _test:

```powershell
docker compose exec rabbitmq rabbitmqctl add_vhost mvp_test
docker compose exec rabbitmq rabbitmqctl set_permissions -p mvp_test mvp '.*' '.*' '.*'
$env:TEST_RABBITMQ_URL = 'amqp://mvp:mvp-local-only@127.0.0.1:5672/mvp_test'
.\.venv\Scripts\python.exe -m pytest
# Только реальные RabbitMQ/HTTP интеграции
.\.venv\Scripts\python.exe -m pytest -m integration
# Остальные проверки без RabbitMQ; PostgreSQL всё равно нужен
.\.venv\Scripts\python.exe -m pytest -m "not integration"
```

Повторный add_vhost не нужен. Test vhost должен быть выделенным: тесты очищают только его tasks.echo/tasks.import/tasks.results и требуют отсутствия других consumers. Dev vhost / не очищается. Интеграции запускают отдельный python -m app.echo_worker с контролируемым исходом, реальный Uvicorn и HTTP SSE, API subscriber в том же loop и PostgreSQL в уникальной схеме. Проверяются persistent-сообщения, успешный/ошибочный исход, повторная доставка после внедрённой ошибки БД, дубли/неизвестные Task, malformed JSON, отключённый настоящий broker, персональная доставка двум подключениям и отсутствие её у другого пользователя. Unit-тесты также проверяют commit до publish, ответ при сбое отправки, создание новой задачи при повторном запуске, медленного клиента и shutdown hub.

