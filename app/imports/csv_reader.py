# Читает CSV порциями и проверяет формат строк без загрузки всего файла в память.
import csv
import os
import re
import stat
from dataclasses import dataclass


class CsvImportError(ValueError):
    """Safe diagnostic: never includes CSV cell contents or filesystem paths."""


@dataclass(frozen=True)
class ProductRow:
    number: int
    values: dict


# Преобразует CSV-поле в положительный PostgreSQL INTEGER или сообщает номер ошибки.
def _positive_id(value: str, field: str, number: int):
    if (
        not value.isascii()
        or not value.isdigit()
        or len(value) > 10
        or not 1 <= int(value) <= 2147483647
    ):
        raise CsvImportError(f"CSV row {number}: invalid {field}")
    return int(value)


# Безопасно открывает разрешённый CSV-файл и проверяет его путь, тип и размер.
def _open_csv(upload_dir, filename, max_bytes):
    if re.fullmatch(r"[0-9a-f]{32}\.csv", filename) is None:
        raise CsvImportError("Unsafe stored CSV filename")
    root = upload_dir.resolve()
    path = root / filename
    descriptor = None
    try:
        path.resolve(strict=True).relative_to(root)
        if path.is_symlink():
            raise CsvImportError("CSV symlinks are not supported")
        descriptor = os.open(
            path,
            os.O_RDONLY
            | getattr(os, "O_NOFOLLOW", 0)
            | getattr(os, "O_BINARY", 0)
            | getattr(os, "O_NONBLOCK", 0),
        )
        info = os.fstat(descriptor)
        if not stat.S_ISREG(info.st_mode):
            raise CsvImportError("CSV must be a regular file")
        if info.st_size > max_bytes:
            raise CsvImportError("CSV exceeds the configured import size limit")
        stream = os.fdopen(descriptor, "r", encoding="utf-8-sig", newline="")
        descriptor = None
        return stream
    except (OSError, ValueError) as exc:
        if isinstance(exc, CsvImportError):
            raise
        raise CsvImportError("CSV file is missing, unsafe or unavailable") from None
    finally:
        if descriptor is not None:
            os.close(descriptor)


# Читает ограниченные по длине строки и сообщает номер ошибки UTF-8.
def _physical_lines(stream):
    number = 1
    while True:
        try:
            line = stream.readline(4097)
        except UnicodeDecodeError as exc:
            number += exc.object[: exc.start].count(b"\n")
            raise CsvImportError(f"CSV row {number}: invalid UTF-8") from None
        if not line:
            return
        if len(line) > 4096:
            raise CsvImportError(f"CSV row {number}: physical line exceeds 4096 characters")
        yield line
        number += 1


# Проверяет заголовки и значения CSV и выдаёт порции строк Products.
def product_batches(upload_dir, filename, *, batch_size: int, max_bytes: int):
    with _open_csv(upload_dir, filename, max_bytes) as stream:
        reader = csv.reader(_physical_lines(stream), strict=True)
        number = 1
        try:
            header = next(reader, None)
            if header is None:
                raise CsvImportError("CSV row 1: empty file")
            header = [cell.strip() for cell in header]
            if len(set(header)) != len(header) or not {"name", "group_id"} <= set(header):
                raise CsvImportError("CSV row 1: required unique headers name,group_id")
            if set(header) - {"name", "group_id", "store_selector_id"}:
                raise CsvImportError("CSV row 1: unsupported columns")
            batch = []
            count = 0
            while True:
                number = reader.line_num + 1
                row = next(reader, None)
                if row is None:
                    break
                if not row or all(not cell.strip() for cell in row):
                    continue
                if len(row) > len(header):
                    raise CsvImportError(f"CSV row {number}: too many columns")
                cells = dict(zip(header, row))
                name = cells.get("name", "").strip()
                if not name or len(name) > 255 or "\x00" in name:
                    raise CsvImportError(
                        f"CSV row {number}: name must contain 1..255 characters without NUL"
                    )
                group_id = _positive_id(cells.get("group_id", "").strip(), "group_id", number)
                selector = cells.get("store_selector_id", "").strip()
                selector_id = (
                    _positive_id(selector, "store_selector_id", number) if selector else None
                )
                batch.append(
                    ProductRow(
                        number,
                        {"name": name, "group_id": group_id, "store_selector_id": selector_id},
                    )
                )
                count += 1
                if len(batch) >= batch_size:
                    yield batch
                    batch = []
            if not count:
                raise CsvImportError(f"CSV row {number}: no product rows")
            if batch:
                yield batch
        except UnicodeError:
            raise CsvImportError(f"CSV row {number}: invalid UTF-8") from None
        except csv.Error:
            raise CsvImportError(
                f"CSV row {number}: invalid CSV syntax or oversized field"
            ) from None
