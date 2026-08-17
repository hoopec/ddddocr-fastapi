from typing import Any, Optional

from pydantic import BaseModel


class APIResponse(BaseModel):
    code: str = "ok"
    data: Any


class ErrorDetail(BaseModel):
    code: str
    message: str


class ErrorResponse(BaseModel):
    error: ErrorDetail


class HealthResponse(BaseModel):
    status: str
    version: str
    ready: Optional[bool] = None
