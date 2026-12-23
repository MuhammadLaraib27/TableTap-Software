from datetime import datetime
from decimal import Decimal

from fastapi import APIRouter, Depends
from pydantic import BaseModel
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.deps import get_db, require_role
from app.core.errors import AppException
from app.models.order import Order
from app.models.staff_user import StaffUser
from app.models.table import Table
from app.models.table_session import TableSession
from app.services import table_session_service as svc
from app.services.ws_manager import ws_manager
from app.utils.enums import ACTIVE_STATUSES
from app.utils.money import money_str

router = APIRouter(prefix="/api/v1/staff/tables", tags=["staff-tables"])

any_staff = require_role("admin", "kitchen", "waiter")
front_of_house = require_role("admin", "waiter")


class SessionOut(BaseModel):
    id: int
    opened_at: datetime
    expires_at: datetime
    opened_by_staff_id: int | None


class TableStateOut(BaseModel):
    table_no: int
    is_active: bool
    is_open: bool
    session: SessionOut | None
    active_orders: int = 0      # new / preparing / ready (still in the kitchen)
    order_count: int = 0        # all non-cancelled orders of this sitting
    running_total: str = "0.00"  # estimate: sum of order totals (final tax is decided at billing)


class CloseIn(BaseModel):
    force: bool = False         # admin only: close even though orders are still in the kitchen


def _session_out(ts: TableSession) -> SessionOut:
    return SessionOut(id=ts.id, opened_at=ts.opened_at, expires_at=svc.expires_at(ts), opened_by_staff_id=ts.opened_by_staff_id)


async def _state(db: AsyncSession, table: Table) -> TableStateOut:
    ts = await svc.get_open_session(db, table.id)
    if not ts:
        return TableStateOut(table_no=table.table_no, is_active=table.is_active, is_open=False, session=None)
    active = [s.value for s in ACTIVE_STATUSES]
    rows = (await db.execute(
        select(func.count(), func.coalesce(func.sum(Order.total), 0),
               func.count().filter(Order.status.in_(active)))
        .where(Order.table_session_id == ts.id, Order.status != "cancelled"))).one()
    return TableStateOut(table_no=table.table_no, is_active=table.is_active, is_open=True, session=_session_out(ts),
                         active_orders=rows[2], order_count=rows[0], running_total=money_str(Decimal(rows[1])))


async def _table(db: AsyncSession, table_no: int) -> Table:
    t = (await db.execute(select(Table).where(Table.table_no == table_no))).scalar_one_or_none()
    if not t:
        raise AppException(404, "NOT_FOUND", "Table not found")
    return t


@router.get("", response_model=list[TableStateOut])
async def list_tables(user: StaffUser = Depends(any_staff), db: AsyncSession = Depends(get_db)):
    """Floor view: every active table with its current sitting."""
    tables = (await db.execute(select(Table).where(Table.is_active == True).order_by(Table.table_no))).scalars().all()  # noqa: E712
    return [await _state(db, t) for t in tables]


@router.get("/{table_no}", response_model=TableStateOut)
async def get_table(table_no: int, user: StaffUser = Depends(any_staff), db: AsyncSession = Depends(get_db)):
    return await _state(db, await _table(db, table_no))


@router.post("/{table_no}/open", response_model=TableStateOut, status_code=201)
async def open_table(table_no: int, user: StaffUser = Depends(front_of_house), db: AsyncSession = Depends(get_db)):
    """Seat guests: after this their QR scan works. One tap for the waiter."""
    table = await _table(db, table_no)
    ts = await svc.open_session(db, table, user.id)
    await ws_manager.broadcast({"event": "table.opened", "data": {"table_no": table_no, "session_id": ts.id}})
    return await _state(db, table)


@router.post("/{table_no}/close", response_model=TableStateOut)
async def close_table(table_no: int, body: CloseIn | None = None, user: StaffUser = Depends(front_of_house),
                      db: AsyncSession = Depends(get_db)):
    """End the sitting: every guest token for this table stops working immediately."""
    force = bool(body and body.force)
    if force and user.role != "admin":
        raise AppException(403, "FORBIDDEN", "Only an admin can force-close a table with active orders")
    table = await _table(db, table_no)
    ts = await svc.close_session(db, table, user.id, force=force)
    await ws_manager.broadcast({"event": "table.closed", "data": {"table_no": table_no, "session_id": ts.id, "reason": ts.close_reason}})
    return await _state(db, table)
