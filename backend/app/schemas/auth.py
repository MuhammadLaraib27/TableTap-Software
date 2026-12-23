from pydantic import BaseModel, Field


class SessionRequest(BaseModel):
    table_no: int = Field(gt=0, le=9999)
    # 64 lowercase hex chars: rejects odd input early (non-ASCII used to crash the compare).
    sig: str = Field(pattern=r"^[0-9a-f]{64}$")
    # Deprecated and ignored: the server now generates session ids. Use POST /session/refresh
    # to renew a token. Kept only so older frontends sending it do not break.
    session_id: str | None = Field(default=None, max_length=64)


class SessionResponse(BaseModel):
    access_token: str
    session_id: str
    table_no: int
    expires_in: int


class StaffLoginRequest(BaseModel):
    username: str = Field(min_length=3, max_length=60)
    password: str = Field(min_length=8, max_length=128)


class StaffTokenResponse(BaseModel):
    access_token: str
    token_type: str = "bearer"
    role: str
    username: str


class StaffMeResponse(BaseModel):
    id: int
    username: str
    role: str
    is_active: bool


class PasswordChangeIn(BaseModel):
    current_password: str = Field(min_length=1, max_length=128)
    new_password: str = Field(min_length=8, max_length=128)
