# Проверяет контракты RabbitMQ для EchoWorker, ImportWorker и результатов задач.
from typing import Literal

from pydantic import Field, model_validator

from app.validate.common import Body, Id


class TaskMessage(Body):
    task_id: Id
    type: Literal["run"]
    entity_type: Literal["store", "product", "sale", "salesman"]
    entity_id: Id


class EchoResult(Body):
    message: str = Field(min_length=1, max_length=1000)


class ImportTaskMessage(Body):
    task_id: Id
    import_source_id: Id
    type: Literal["import_products"] = "import_products"


class ImportProductsResult(Body):
    import_source_id: Id
    imported_rows: int = Field(ge=0, strict=True)


class TaskResult(Body):
    task_id: Id
    status: Literal["successful", "failed"]
    result: EchoResult | ImportProductsResult | None = None
    error: str | None = Field(default=None, min_length=1, max_length=2000)

    # Проверяет согласованность статуса, результата и ошибки в сообщении worker.
    @model_validator(mode="after")
    def check_outcome(self):
        if self.status == "successful" and (self.result is None or self.error is not None):
            raise ValueError("Successful result requires result and no error")
        if self.status == "failed" and (self.error is None or self.result is not None):
            raise ValueError("Failed result requires error and no result")
        return self
