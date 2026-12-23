from pydantic import BaseModel

class ErrorResponse(BaseModel):
    code: str
    message: str
    details: dict | None = None

class FieldError(BaseModel):
    field: str
    message: str