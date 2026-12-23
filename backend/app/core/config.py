from pydantic import field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

# Secrets that must never be accepted outside DEBUG mode.
_PLACEHOLDER_PREFIXES = ("dev-", "change-me", "changeme", "secret", "replace")


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore", env_ignore_empty=True)

    APP_NAME: str = "TableTap"
    # Secure by default: you must opt in to DEBUG explicitly (see .env.example).
    DEBUG: bool = False
    ENABLE_DOCS: bool = False          # Swagger UI / OpenAPI. Always on when DEBUG=true.
    AUTO_CREATE_TABLES: bool = True    # set to false in production and use `alembic upgrade head`
    LOG_LEVEL: str = "INFO"

    DATABASE_URL: str = "postgresql+asyncpg://tabletap:tabletap@localhost:5432/tabletap"
    JWT_SECRET: str = "dev-secret-change-me-please-32chars"
    JWT_ALG: str = "HS256"

    CUSTOMER_TOKEN_MINUTES: int = 30
    CUSTOMER_REFRESH_GRACE_HOURS: int = 6   # an expired guest token can be refreshed for this long
    STAFF_TOKEN_HOURS: int = 24             # absolute lifetime of a staff token
    STAFF_SESSION_IDLE_DAYS: int = 30
    MAX_ACTIVE_ORDERS_PER_SESSION: int = 3
    MAX_ACTIVE_ORDERS_PER_TABLE: int = 8
    # How a guest gets access to a table:
    #   staff_open (default): staff opens the table first; QR alone is not enough.
    #   open_qr: the first QR scan opens the table (old behaviour; only for venues without waiters).
    TABLE_ACCESS_MODE: str = "staff_open"
    TABLE_SESSION_MAX_HOURS: int = 8        # an open table closes itself after this long
    FISCAL_PROVIDER: str = "none"          # tax-authority integration key (see services/fiscal.py)
    TABLE_ORDERS_PER_MINUTE: int = 6        # orders per table per minute (all guests of that table)

    FRONTEND_BASE_URL: str = "http://localhost:3000"
    API_BASE_URL: str = "http://localhost:8000"
    CORS_ORIGINS: str = "http://localhost:3000,http://localhost:8000"

    TIMEZONE: str = "Asia/Karachi"
    # Hour at which the restaurant's "business day" starts (0 = midnight). Use e.g. 5 for
    # places open past midnight: invoice numbering and daily reports roll over at that hour.
    BUSINESS_DAY_START_HOUR: int = 0
    MEDIA_DIR: str = "./media"
    MAX_UPLOAD_MB: int = 2
    MAX_IMAGE_PIXELS: int = 25_000_000

    @field_validator("TABLE_ACCESS_MODE")
    @classmethod
    def _mode(cls, v: str) -> str:
        if v not in ("staff_open", "open_qr"):
            raise ValueError("TABLE_ACCESS_MODE must be staff_open or open_qr")
        return v

    @field_validator("BUSINESS_DAY_START_HOUR")
    @classmethod
    def _hour(cls, v: int) -> int:
        if not 0 <= v <= 12:
            raise ValueError("BUSINESS_DAY_START_HOUR must be between 0 and 12")
        return v

    @property
    def cors_list(self) -> list[str]:
        return [x.strip() for x in self.CORS_ORIGINS.split(",") if x.strip()]

    @property
    def docs_enabled(self) -> bool:
        return self.DEBUG or self.ENABLE_DOCS

    def secret_is_weak(self) -> bool:
        s = self.JWT_SECRET.strip().lower()
        return len(self.JWT_SECRET) < 32 or s.startswith(_PLACEHOLDER_PREFIXES)


settings = Settings()
