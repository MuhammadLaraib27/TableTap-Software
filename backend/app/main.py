import logging
import time
import uuid
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles
from slowapi import _rate_limit_exceeded_handler
from slowapi.errors import RateLimitExceeded
from sqlalchemy.exc import IntegrityError

from app.core.config import settings
from app.core.errors import (AppException, app_exception_handler, integrity_exception_handler,
                             unhandled_exception_handler, validation_exception_handler)
from app.core.rate_limit import limiter
from app.db.session import init_db
from app.services.bootstrap import ensure_default_payment_methods
from app.routers import (admin_invoices, admin_menu, admin_reports, admin_settings, admin_staff,
                         admin_tables, customer, staff_auth, staff_billing, staff_orders, staff_tables, ws)

VERSION = "1.0.0"
logging.basicConfig(level=settings.LOG_LEVEL.upper(),
                    format="%(asctime)s %(levelname)s %(name)s %(message)s")
access_log = logging.getLogger("tabletap.access")


@asynccontextmanager
async def lifespan(app: FastAPI):
    Path(settings.MEDIA_DIR).mkdir(parents=True, exist_ok=True)
    if not settings.DEBUG and settings.secret_is_weak():
        raise RuntimeError("JWT_SECRET is missing, too short (<32) or a placeholder. "
                           "Generate one with: openssl rand -hex 32")
    if settings.AUTO_CREATE_TABLES:
        await init_db()
    from app.services.fiscal import get_fiscal_provider
    get_fiscal_provider()          # fail fast on an unknown FISCAL_PROVIDER
    await ensure_default_payment_methods()
    yield


app = FastAPI(title="TableTap API", version=VERSION, lifespan=lifespan,
              docs_url="/docs" if settings.docs_enabled else None,
              redoc_url=None,
              openapi_url="/openapi.json" if settings.docs_enabled else None)

app.state.limiter = limiter
app.add_exception_handler(RateLimitExceeded, _rate_limit_exceeded_handler)
app.add_exception_handler(AppException, app_exception_handler)
app.add_exception_handler(RequestValidationError, validation_exception_handler)
app.add_exception_handler(IntegrityError, integrity_exception_handler)
app.add_exception_handler(Exception, unhandled_exception_handler)

app.add_middleware(CORSMiddleware, allow_origins=settings.cors_list,
                   allow_credentials=False, allow_methods=["*"], allow_headers=["*"],
                   expose_headers=["Content-Disposition", "X-Request-ID"])


@app.middleware("http")
async def request_log(request: Request, call_next):
    rid = request.headers.get("X-Request-ID") or uuid.uuid4().hex[:12]
    t0 = time.perf_counter()
    try:
        response = await call_next(request)
    except Exception:
        access_log.exception("rid=%s %s %s -> unhandled", rid, request.method, request.url.path)
        raise
    response.headers["X-Request-ID"] = rid
    access_log.info("rid=%s %s %s -> %s %.0fms", rid, request.method, request.url.path,
                    response.status_code, (time.perf_counter() - t0) * 1000)
    return response


app.mount("/media", StaticFiles(directory=settings.MEDIA_DIR, check_dir=False), name="media")

for r in (customer, staff_auth, staff_orders, admin_menu, admin_tables, admin_settings,
          admin_staff, admin_invoices, admin_reports, staff_tables, staff_billing, ws):
    app.include_router(r.router)


@app.get("/health")
async def health():
    return {"status": "ok", "app": "tabletap", "version": VERSION}
