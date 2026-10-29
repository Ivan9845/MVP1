# Загружает отдельные TOML-настройки API и workers; секреты читает из окружения и .env.
import tomllib
from pathlib import Path
from typing import ClassVar, Literal

from pydantic import Field, SecretStr, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict
from sqlalchemy.engine import make_url
from sqlalchemy.exc import ArgumentError

CONFIG_DIR = Path(__file__).resolve().parents[1] / "config"
_ENV_ONLY = {"database_url", "rabbitmq_url", "jwt_secret", "demo_password", "demo_admin_password"}


class BrokerSettings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env", env_file_encoding="utf-8", extra="ignore", hide_input_in_errors=True
    )
    _toml_file: ClassVar[str] = "main.toml"
    _toml_section: ClassVar[str | None] = None

    # Локальный fallback сохраняет совместимость с существующей .env без RABBITMQ_URL.
    rabbitmq_url: SecretStr = SecretStr("amqp://mvp:mvp-local-only@127.0.0.1:5672/")
    rabbitmq_prefetch: int = Field(ge=1, le=100)
    rabbitmq_publish_timeout: float = Field(gt=0, le=60)
    rabbitmq_retry_delay: float = Field(ge=0.1, le=300)
    rabbitmq_graceful_timeout: float = Field(gt=0, le=300)

    # Читает только файл и секцию текущего процесса, отклоняя секреты и опечатки в TOML.
    @classmethod
    def _toml_values(cls):
        path = CONFIG_DIR / cls._toml_file
        with path.open("rb") as source:
            values = tomllib.load(source)
        if cls._toml_section is not None:
            values = values.get(cls._toml_section)
        if not isinstance(values, dict):
            raise ValueError(f"Missing TOML section {cls._toml_section!r} in {path.name}")
        if _ENV_ONLY.intersection(key.casefold() for key in values):
            raise ValueError(
                f"Connection URLs and secrets must be stored in environment, not {path.name}"
            )
        unknown = values.keys() - cls.model_fields.keys()
        if unknown:
            raise ValueError(f"Unknown settings in {path.name}: {', '.join(sorted(unknown))}")
        return values

    # Сохраняет приоритет: аргументы Python, окружение, .env, TOML, файлы секретов, defaults.
    @classmethod
    def settings_customise_sources(
        cls, settings_cls, init_settings, env_settings, dotenv_settings, file_secret_settings
    ):
        return init_settings, env_settings, dotenv_settings, cls._toml_values, file_secret_settings


class DatabaseSettings(BrokerSettings):
    database_url: str = "postgresql+asyncpg://mvp:mvp@localhost:5432/mvp"
    database_schema: str | None = Field(default=None, pattern=r"^[a-zA-Z_][a-zA-Z0-9_]*$")
    environment: Literal["development", "test", "production"]
    upload_dir: Path

    # Проверяет, что DATABASE_URL использует драйвер postgresql+asyncpg.
    @field_validator("database_url")
    @classmethod
    def require_async_postgresql(cls, value: str) -> str:
        try:
            driver = make_url(value).drivername
        except ArgumentError as exc:
            raise ValueError("DATABASE_URL must be a valid PostgreSQL connection URL") from exc
        if driver != "postgresql+asyncpg":
            raise ValueError("DATABASE_URL must use the postgresql+asyncpg driver")
        return value


class MainSettings(DatabaseSettings):
    app_name: str
    jwt_secret: SecretStr | None = Field(default=None, min_length=32)
    jwt_expire_minutes: int = Field(ge=1, le=1440)
    sse_queue_size: int = Field(ge=1, le=10000)
    sse_keepalive_seconds: float = Field(ge=0.1, le=300)
    import_max_file_size_mb: float = Field(gt=0, le=1024)
    demo_password: SecretStr | None = Field(default=None, min_length=12, max_length=1024)
    demo_admin_password: SecretStr | None = Field(default=None, min_length=12, max_length=1024)
    demo_admin_name: str


class EchoWorkerSettings(BrokerSettings):
    _toml_file: ClassVar[str] = "workers.toml"
    _toml_section: ClassVar[str] = "echo"

    echo_min_delay: float = Field(ge=0, le=300)
    echo_max_delay: float = Field(ge=0, le=300)
    echo_fail_rate: float = Field(ge=0, le=1)

    # Проверяет диапазон задержек только EchoWorker, не затрагивая API и ImportWorker.
    @model_validator(mode="after")
    def check_echo_delay(self):
        if self.echo_max_delay < self.echo_min_delay:
            raise ValueError("ECHO_MAX_DELAY must be >= ECHO_MIN_DELAY")
        return self


class ImportWorkerSettings(DatabaseSettings):
    _toml_file: ClassVar[str] = "workers.toml"
    _toml_section: ClassVar[str] = "import"

    import_batch_size: int = Field(ge=1, le=5000)
    import_max_file_size_mb: float = Field(gt=0, le=1024)
    import_max_retries: int = Field(ge=0, le=10)


# Совместимое имя для прежних импортов; оно всегда означает настройки API.
Settings = MainSettings
