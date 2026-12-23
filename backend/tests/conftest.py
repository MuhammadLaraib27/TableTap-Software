"""Test setup. Uses a throw-away PostgreSQL:
  * TEST_DATABASE_URL (postgresql+asyncpg://...) if set, else
  * an embedded server via `pgserver` (pip install -r requirements-dev.txt).
The environment MUST be configured before the app is imported."""
import os
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

_url = os.environ.get("TEST_DATABASE_URL")
if not _url:
    import pgserver
    _srv = pgserver.get_server(tempfile.mkdtemp(prefix="tt_pg_"), cleanup_mode="stop")
    _url = "postgresql+asyncpg://postgres@/postgres?host=" + _srv.get_uri().split("host=")[1]

os.environ.update(
    DATABASE_URL=_url, JWT_SECRET="t" * 48, TABLE_ACCESS_MODE="staff_open", DEBUG="true", MEDIA_DIR=tempfile.mkdtemp(prefix="tt_media_"),
    MAX_ACTIVE_ORDERS_PER_SESSION="3", MAX_ACTIVE_ORDERS_PER_TABLE="8", TABLE_ORDERS_PER_MINUTE="1000",
)

import asyncio  # noqa: E402
import itertools  # noqa: E402
import logging  # noqa: E402

logging.raiseExceptions = False   # pgserver logs while the interpreter shuts down
_TABLE_NOS = itertools.count(101)

import httpx  # noqa: E402
import pytest  # noqa: E402
import pytest_asyncio  # noqa: E402
from sqlalchemy import select, text  # noqa: E402

from app.core.config import settings  # noqa: E402
from app.core.rate_limit import limiter  # noqa: E402
from app.db.session import SessionLocal, engine  # noqa: E402
from app.main import app  # noqa: E402
from app.models.table import Table  # noqa: E402
from scripts.seed import main as seed_main  # noqa: E402


@pytest.fixture(scope="session")
def event_loop_policy():
    return asyncio.DefaultEventLoopPolicy()


@pytest_asyncio.fixture(loop_scope="session", scope="session", autouse=True)
async def _app_lifespan():
    limiter.enabled = False
    async with app.router.lifespan_context(app):
        await seed_main()
        yield
    await engine.dispose()


@pytest_asyncio.fixture(loop_scope="session")
async def client(_app_lifespan):
    transport = httpx.ASGITransport(app=app, raise_app_exceptions=False)
    async with httpx.AsyncClient(transport=transport, base_url="http://t", timeout=60) as c:
        yield c


@pytest_asyncio.fixture(loop_scope="session")
async def admin(client):
    r = await client.post("/api/v1/staff/login", json={"username": "admin", "password": "admin12345"})
    return {"Authorization": f"Bearer {r.json()['access_token']}"}


@pytest_asyncio.fixture(loop_scope="session")
async def kitchen(client):
    r = await client.post("/api/v1/staff/login", json={"username": "kitchen", "password": "kitchen12345"})
    return {"Authorization": f"Bearer {r.json()['access_token']}"}


@pytest_asyncio.fixture(loop_scope="session")
async def make_table():
    """Create a fresh table (isolates tests from each other); returns (table_no, sig)."""
    async def _make(open_session: bool = True):
        from app.models.table_session import TableSession
        async with SessionLocal() as db:
            t = Table(table_no=next(_TABLE_NOS)); db.add(t); await db.flush()
            if open_session:
                db.add(TableSession(table_id=t.id, status="open"))
            await db.commit(); await db.refresh(t)
            return t.table_no, t.sig
    return _make


@pytest_asyncio.fixture(loop_scope="session")
async def guest(client, make_table):
    """Returns async fn -> (auth headers, session_id, table_no) for a guest on a (new or given) table."""
    async def _guest(table=None):
        tno, sig = table or await make_table()
        r = await client.post("/api/v1/session", json={"table_no": tno, "sig": sig})
        j = r.json()
        return {"Authorization": f"Bearer {j['access_token']}"}, j["session_id"], (tno, sig)
    return _guest


@pytest.fixture
def db():
    return SessionLocal


@pytest.fixture
def cfg():
    return settings


def item_payload(item_id=1, qty=1):
    return {"items": [{"menu_item_id": item_id, "quantity": qty}]}


__all__ = ["text", "select"]


@pytest_asyncio.fixture(loop_scope="session")
async def waiter(client, admin):
    r = await client.post("/api/v1/admin/staff", headers=admin, json={"username": "waiter1", "password": "waiter12345", "role": "waiter"})
    assert r.status_code in (201, 409), r.text
    t = await client.post("/api/v1/staff/login", json={"username": "waiter1", "password": "waiter12345"})
    return {"Authorization": f"Bearer {t.json()['access_token']}"}
