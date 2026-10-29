# Проверяет разделение TOML-настроек процессов, приоритет окружения и ошибки конфигурации.
import tomllib

import pytest
from pydantic import ValidationError

from app.core import config
from app.core.config import EchoWorkerSettings, ImportWorkerSettings, MainSettings


# Изолирует настройки теста от локальной .env и переменных запустившего pytest процесса.
@pytest.fixture(autouse=True)
def clean_settings_environment(monkeypatch):
    for settings_class in (MainSettings, EchoWorkerSettings, ImportWorkerSettings):
        for field in settings_class.model_fields:
            monkeypatch.delenv(field.upper(), raising=False)
            monkeypatch.delenv(field, raising=False)


# Копирует поставляемые TOML в временный каталог для независимой проверки изменений.
@pytest.fixture
def config_files(tmp_path, monkeypatch):
    for filename in ("main.toml", "workers.toml"):
        (tmp_path / filename).write_bytes((config.CONFIG_DIR / filename).read_bytes())
    monkeypatch.setattr(config, "CONFIG_DIR", tmp_path)
    return tmp_path


# Проверяет значения отдельных профилей и отсутствие настроек другого процесса.
def test_process_profiles_are_separate():
    main = MainSettings(_env_file=None)
    echo = EchoWorkerSettings(_env_file=None)
    importer = ImportWorkerSettings(_env_file=None)
    assert main.rabbitmq_prefetch == echo.rabbitmq_prefetch == 10
    assert importer.rabbitmq_prefetch == 1
    assert not hasattr(main, "echo_fail_rate") and not hasattr(main, "import_batch_size")
    assert not hasattr(echo, "database_url") and not hasattr(echo, "jwt_secret")
    assert not hasattr(importer, "jwt_secret") and not hasattr(importer, "echo_fail_rate")
    assert importer.upload_dir == main.upload_dir
    assert importer.import_max_file_size_mb == main.import_max_file_size_mb


# Проверяет приоритет Python-аргументов, окружения, .env и TOML в указанном порядке.
def test_settings_source_priority(config_files, tmp_path, monkeypatch):
    dotenv = tmp_path / "settings.env"
    dotenv.write_text("SSE_QUEUE_SIZE=21\n", encoding="utf-8")
    assert MainSettings(_env_file=None).sse_queue_size == 100
    assert MainSettings(_env_file=dotenv).sse_queue_size == 21
    monkeypatch.setenv("SSE_QUEUE_SIZE", "22")
    assert MainSettings(_env_file=dotenv).sse_queue_size == 22
    assert MainSettings(sse_queue_size=23, _env_file=dotenv).sse_queue_size == 23


# Проверяет чтение изменённого main.toml без зависимости от workers.toml.
def test_main_reads_only_its_file(config_files):
    path = config_files / "main.toml"
    path.write_text(
        path.read_text(encoding="utf-8").replace("sse_queue_size = 100", "sse_queue_size = 17"),
        encoding="utf-8",
    )
    (config_files / "workers.toml").write_text("invalid toml [[[", encoding="utf-8")
    assert MainSettings(_env_file=None).sse_queue_size == 17


# Проверяет чтение выбранной worker-секции независимо от значений другой секции и API.
@pytest.mark.parametrize(
    "settings_class, valid_section, invalid_section, key, value",
    [
        (EchoWorkerSettings, "echo", "import", "echo_fail_rate", 0.75),
        (ImportWorkerSettings, "import", "echo", "import_batch_size", 37),
    ],
)
def test_worker_reads_only_its_section(
    config_files, settings_class, valid_section, invalid_section, key, value
):
    path = config_files / "workers.toml"
    values = tomllib.loads(path.read_text(encoding="utf-8"))[valid_section]
    values[key] = value
    lines = [f"[{valid_section}]"]
    for name, setting in values.items():
        lines.append(f'{name} = "{setting}"' if isinstance(setting, str) else f"{name} = {setting}")
    lines.extend([f"[{invalid_section}]", 'unknown_setting = "invalid"'])
    path.write_text("\n".join(lines), encoding="utf-8")
    (config_files / "main.toml").write_text("invalid toml [[[", encoding="utf-8")
    assert getattr(settings_class(_env_file=None), key) == value


# Проверяет, что workers не валидируют чужие JWT/SSE-настройки, а EchoWorker не требует БД.
def test_workers_ignore_unrelated_environment(monkeypatch):
    monkeypatch.setenv("JWT_SECRET", "short")
    monkeypatch.setenv("DEMO_PASSWORD", "short")
    monkeypatch.setenv("SSE_QUEUE_SIZE", "invalid")
    monkeypatch.setenv("DATABASE_URL", "invalid")
    assert EchoWorkerSettings(_env_file=None).echo_max_delay == 3
    monkeypatch.delenv("DATABASE_URL")
    assert ImportWorkerSettings(_env_file=None).import_batch_size == 1000
    with pytest.raises(ValidationError):
        MainSettings(_env_file=None)


# Проверяет валидацию диапазонов из TOML и соотношения задержек EchoWorker.
@pytest.mark.parametrize(
    "filename, before, after, settings_class",
    [
        ("main.toml", "sse_queue_size = 100", "sse_queue_size = 0", MainSettings),
        ("workers.toml", "import_batch_size = 1000", "import_batch_size = 0", ImportWorkerSettings),
        ("workers.toml", "echo_min_delay = 0.5", "echo_min_delay = 5.0", EchoWorkerSettings),
    ],
)
def test_invalid_toml_values_fail(config_files, filename, before, after, settings_class):
    path = config_files / filename
    path.write_text(path.read_text(encoding="utf-8").replace(before, after), encoding="utf-8")
    with pytest.raises(ValidationError):
        settings_class(_env_file=None)


# Проверяет понятный отказ при опечатке в имени TOML-настройки.
def test_unknown_toml_setting_is_rejected(config_files):
    with (config_files / "main.toml").open("a", encoding="utf-8") as file:
        file.write("\nsse_queue_szie = 50\n")
    with pytest.raises(ValueError, match="Unknown settings.*sse_queue_szie"):
        MainSettings(_env_file=None)


# Проверяет запрет хранения секретов/URL в TOML без вывода самих значений в ошибку.
@pytest.mark.parametrize("key", ["jwt_secret", "database_url", "rabbitmq_url"])
def test_secrets_stay_in_environment(config_files, key):
    with (config_files / "main.toml").open("a", encoding="utf-8") as file:
        file.write(f'\n{key} = "private-value-must-not-appear"\n')
    with pytest.raises(ValueError, match="must be stored in environment") as error:
        MainSettings(_env_file=None)
    assert "private-value-must-not-appear" not in str(error.value)


# Проверяет явную ошибку при отсутствии секции worker вместо подстановки профиля API.
def test_missing_worker_section_is_rejected(config_files):
    (config_files / "workers.toml").write_text("[echo]\n", encoding="utf-8")
    with pytest.raises(ValueError, match="Missing TOML section 'import'"):
        ImportWorkerSettings(_env_file=None)


# Проверяет поиск поставляемых TOML относительно модуля, даже если текущий каталог другой.
def test_config_location_is_independent_of_working_directory(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)
    assert MainSettings(_env_file=None).app_name == "Backend MVP"
    assert EchoWorkerSettings(_env_file=None).echo_fail_rate == 0.3
    assert ImportWorkerSettings(_env_file=None).import_batch_size == 1000


# Проверяет сохранение общего пути загрузок и подключения через прежние переменные окружения.
def test_shared_environment_overrides_both_processes(tmp_path, monkeypatch):
    monkeypatch.setenv("UPLOAD_DIR", str(tmp_path / "shared"))
    monkeypatch.setenv("DATABASE_URL", "postgresql+asyncpg://test@localhost/example_test")
    monkeypatch.setenv("RABBITMQ_URL", "amqp://test@localhost/example_test")
    main = MainSettings(_env_file=None)
    worker = ImportWorkerSettings(_env_file=None)
    assert main.upload_dir == worker.upload_dir == tmp_path / "shared"
    assert main.database_url == worker.database_url
    assert main.rabbitmq_url == worker.rabbitmq_url
