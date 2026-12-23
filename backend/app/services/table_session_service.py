from datetime import datetime, timedelta, timezone

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.errors import AppException
from app.models.order import Order
from app.models.table import Table
from app.models.table_session import TableSession
from app.services.audit import audit
from app.utils.enums import ACTIVE_STATUSES


def expires_at(ts: TableSession) -> datetime:
    opened = ts.opened_at if ts.opened_at.tzinfo else ts.opened_at.replace(tzinfo=timezone.utc)
    return opened + timedelta(hours=settings.TABLE_SESSION_MAX_HOURS)


async def get_open_session(db: AsyncSession, table_id: int) -> TableSession | None:
    """The table's open session, or None. A session past TABLE_SESSION_MAX_HOURS is closed here."""
    ts = (await db.execute(select(TableSession).where(
        TableSession.table_id == table_id, TableSession.status == "open"))).scalar_one_or_none()
    if ts and datetime.now(timezone.utc) > expires_at(ts):
        ts.status, ts.closed_at, ts.close_reason = "closed", datetime.now(timezone.utc), "timeout"
        await db.commit()
        return None
    return ts


async def open_session(db: AsyncSession, table: Table, staff_id: int | None) -> TableSession:
    table_id, table_no = table.id, table.table_no   # read now: rollback() below expires ORM attributes
    if not table.is_active:
        raise AppException(409, "TABLE_INACTIVE", "This table is deactivated")
    if await get_open_session(db, table_id):
        raise AppException(409, "TABLE_ALREADY_OPEN", "This table is already open", {"table_no": table_no})
    ts = TableSession(table_id=table_id, status="open", opened_by_staff_id=staff_id)
    db.add(ts)
    try:
        await db.flush()
    except IntegrityError:   # two people opened it at the same moment
        await db.rollback()
        raise AppException(409, "TABLE_ALREADY_OPEN", "This table is already open", {"table_no": table_no})
    audit(db, staff_id, "table.open", f"table:{table_no}", session=ts.id)
    await db.commit()
    await db.refresh(ts)
    return ts


async def active_order_count(db: AsyncSession, table_session_id: int) -> int:
    return (await db.execute(select(func.count()).select_from(Order).where(
        Order.table_session_id == table_session_id,
        Order.status.in_([s.value for s in ACTIVE_STATUSES])))).scalar() or 0


async def close_session(db: AsyncSession, table: Table, staff_id: int, *, force: bool, reason: str = "manual") -> TableSession:
    ts = await get_open_session(db, table.id)
    if not ts:
        raise AppException(409, "TABLE_NOT_OPEN", "This table is not open", {"table_no": table.table_no})
    pending = await active_order_count(db, ts.id)
    if pending and not force:
        raise AppException(409, "ACTIVE_ORDERS", "Some orders are still in the kitchen",
                           {"table_no": table.table_no, "active_orders": pending})
    ts.status, ts.closed_at, ts.closed_by_staff_id = "closed", datetime.now(timezone.utc), staff_id
    ts.close_reason = "forced" if (pending and force) else reason
    audit(db, staff_id, "table.close", f"table:{table.table_no}", session=ts.id, reason=ts.close_reason, active_orders=pending)
    await db.commit()
    await db.refresh(ts)
    return ts
