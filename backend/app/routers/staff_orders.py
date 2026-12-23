from datetime import datetime, time, timedelta
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends, Query
from sqlalchemy import select, func
from sqlalchemy.ext.asyncio import AsyncSession
from app.core.deps import get_db, require_role
from app.core.config import settings
from app.core.errors import AppException
from app.models.order import Order
from app.models.order_status_history import OrderStatusHistory
from app.models.invoice import Invoice
from app.models.table import Table
from app.models.staff_user import StaffUser
from app.schemas.order import OrderOut, OrderItemOut, StatusHistoryOut, StatusUpdateIn
from app.schemas.common import Paginated
from app.services import order_service
from app.services.ws_manager import ws_manager
from app.utils.enums import OrderStatus
from app.utils.money import money_str

router = APIRouter(prefix="/api/v1/admin", tags=["staff-orders"])

def _to_out(o: Order, table_no: int, invoice_no: str | None, hist=None) -> OrderOut:
    return OrderOut(
        id=o.id, public_id=o.public_id, table_no=table_no, table_session_id=o.table_session_id,
        session_id=None,  # guest session ids are never exposed to staff
        status=o.status,
        items=[OrderItemOut(id=i.id, menu_item_id=i.menu_item_id, name=i.name_snapshot,
                            price=money_str(i.price_snapshot), quantity=i.quantity, note=i.note,
                            line_total=money_str(i.line_total)) for i in o.items],
        subtotal=money_str(o.subtotal), tax_percent=money_str(o.tax_percent), tax=money_str(o.tax),
        service_charge_percent=money_str(o.service_charge_percent), service_charge=money_str(o.service_charge),
        total=money_str(o.total), created_at=o.created_at.isoformat(), updated_at=o.updated_at.isoformat(),
        invoice_no=invoice_no,
        status_history=[StatusHistoryOut(from_status=h.from_status, to_status=h.to_status,
                                         changed_by_staff_id=h.changed_by_staff_id,
                                         changed_at=h.changed_at.isoformat()) for h in hist] if hist else None,
    )


async def _orders_full(db, orders: list[Order], with_history=False) -> list[OrderOut]:
    """Build many OrderOut with 2-3 queries total instead of 2-3 per order."""
    if not orders:
        return []
    ids = [o.id for o in orders]
    tables = {t.id: t.table_no for t in (await db.execute(
        select(Table).where(Table.id.in_({o.table_id for o in orders})))).scalars().all()}
    invs = {i.order_id: i.invoice_no for i in (await db.execute(
        select(Invoice).where(Invoice.order_id.in_(ids)))).scalars().all()}
    hist: dict[int, list] = {}
    if with_history:
        for h in (await db.execute(select(OrderStatusHistory).where(OrderStatusHistory.order_id.in_(ids))
                                   .order_by(OrderStatusHistory.changed_at, OrderStatusHistory.id))).scalars().all():
            hist.setdefault(h.order_id, []).append(h)
    return [_to_out(o, tables.get(o.table_id, 0), invs.get(o.id), hist.get(o.id)) for o in orders]


async def _order_full(db, order_id, with_history=True):
    o = await db.get(Order, order_id)
    if not o:
        raise AppException(404, "NOT_FOUND", "Order not found")
    return (await _orders_full(db, [o], with_history))[0]


def _parse_day(value: str | None, field: str):
    if not value:
        return None
    try:
        return datetime.strptime(value, "%Y-%m-%d").date()
    except ValueError:
        raise AppException(422, "VALIDATION_ERROR", "Invalid date",
                           {"fields": [{"field": field, "message": "use YYYY-MM-DD"}]})


@router.get("/orders", response_model=Paginated[OrderOut])
async def list_orders(
    status: str | None = None, table_no: int | None = None,
    date_from: str | None = None, date_to: str | None = None,
    page: int = Query(1, ge=1), page_size: int = Query(20, ge=1, le=100),
    user: StaffUser = Depends(require_role("admin", "kitchen", "waiter")),
    db: AsyncSession = Depends(get_db),
):
    q = select(Order).order_by(Order.created_at.desc(), Order.id.desc())
    if status:
        statuses = [s.strip() for s in status.split(",") if s.strip()]
        valid = {s.value for s in OrderStatus}
        unknown = [s for s in statuses if s not in valid]
        if unknown:
            raise AppException(422, "VALIDATION_ERROR", "Unknown status",
                               {"fields": [{"field": "status", "message": f"unknown: {', '.join(unknown)}"}]})
        q = q.where(Order.status.in_(statuses))
    if table_no is not None:
        t = (await db.execute(select(Table).where(Table.table_no == table_no))).scalar_one_or_none()
        q = q.where(Order.table_id == (t.id if t else -1))  # unknown table -> empty list, not everything
    tz = ZoneInfo(settings.TIMEZONE)
    d_from, d_to = _parse_day(date_from, "date_from"), _parse_day(date_to, "date_to")
    if d_from:
        q = q.where(Order.created_at >= datetime.combine(d_from, time.min, tzinfo=tz))
    if d_to:
        q = q.where(Order.created_at < datetime.combine(d_to + timedelta(days=1), time.min, tzinfo=tz))
    total = (await db.execute(select(func.count()).select_from(q.order_by(None).subquery()))).scalar() or 0
    rows = (await db.execute(q.offset((page - 1) * page_size).limit(page_size))).scalars().all()
    return Paginated[OrderOut](items=await _orders_full(db, list(rows)), total=total, page=page, page_size=page_size)


@router.get("/orders/{order_id}", response_model=OrderOut)
async def get_order(order_id: int,
                    user: StaffUser = Depends(require_role("admin", "kitchen", "waiter")),
                    db: AsyncSession = Depends(get_db)):
    return await _order_full(db, order_id)

@router.patch("/orders/{order_id}/status", response_model=OrderOut)
async def update_status(order_id: int, body: StatusUpdateIn,
                        user: StaffUser = Depends(require_role("admin", "kitchen", "waiter")),
                        db: AsyncSession = Depends(get_db)):
    o = await db.get(Order, order_id)
    if not o: raise AppException(404, "NOT_FOUND", "Order not found")
    try: new_status = OrderStatus(body.status)
    except ValueError: raise AppException(422, "VALIDATION_ERROR", "Invalid status",
                                         {"fields": [{"field": "status", "message": "invalid"}]})
    o = await order_service.transition(db, o, new_status, user.id)
    out = await _order_full(db, o.id)
    await ws_manager.broadcast({"event": "order.updated", "data": out.model_dump()})
    return out