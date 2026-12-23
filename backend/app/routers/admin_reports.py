from datetime import datetime, time, timedelta
from decimal import Decimal
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Depends, Query
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.deps import get_db, require_role
from app.core.errors import AppException
from app.models.billing import Bill
from app.models.order import Order
from app.models.order_item import OrderItem
from app.services.invoice_service import business_day
from app.utils.money import money_str

router = APIRouter(prefix="/api/v1/admin/reports", tags=["admin-reports"],
                   dependencies=[Depends(require_role("admin"))])


@router.get("/daily")
async def daily_report(date_str: str | None = Query(None, alias="date"), db: AsyncSession = Depends(get_db)):
    """`payments` = money actually settled (paid bills, by payment time): this is the figure to
    reconcile the till against (`expected_cash`). The order-based fields below are the value ORDERED.

    Report for one *business day* (starts at BUSINESS_DAY_START_HOUR, local time).

    `order_count`/`total` cover every non-cancelled order placed that day, i.e. the value
    ORDERED. TableTap has no payment step yet, so `served_total` (orders marked served) is
    the closest thing to realised sales; `by_status` shows where the rest is stuck."""
    tz = ZoneInfo(settings.TIMEZONE)
    if date_str:
        try:
            d = datetime.strptime(date_str, "%Y-%m-%d").date()
        except ValueError:
            raise AppException(422, "VALIDATION_ERROR", "Invalid date",
                               {"fields": [{"field": "date", "message": "use YYYY-MM-DD"}]})
    else:
        d = business_day()
    start = datetime.combine(d, time(settings.BUSINESS_DAY_START_HOUR), tzinfo=tz)
    end = start + timedelta(days=1)   # half-open window [start, end)

    rows = (await db.execute(select(Order).where(Order.created_at >= start, Order.created_at < end))).scalars().all()
    live = [o for o in rows if o.status != "cancelled"]
    cancelled = [o for o in rows if o.status == "cancelled"]
    served = [o for o in rows if o.status == "served"]
    by_status: dict[str, int] = {}
    for o in rows:
        by_status[o.status] = by_status.get(o.status, 0) + 1

    def tot(os, attr):
        return sum((getattr(o, attr) for o in os), Decimal("0.00"))

    top = []
    if live:
        top = (await db.execute(
            select(OrderItem.name_snapshot, func.sum(OrderItem.quantity).label("qty"))
            .where(OrderItem.order_id.in_([o.id for o in live]))
            .group_by(OrderItem.name_snapshot).order_by(func.sum(OrderItem.quantity).desc()).limit(10)
        )).all()

    bills = (await db.execute(select(Bill).where(Bill.paid_at >= start, Bill.paid_at < end))).scalars().all()
    paid = [b for b in bills if b.status == "paid"]
    voided = [b for b in bills if b.status == "void"]
    by_method: dict[str, dict] = {}
    for b in paid:
        m = by_method.setdefault(b.method_code, {"count": 0, "total": Decimal("0.00"), "tax": Decimal("0.00"), "tip": Decimal("0.00")})
        m["count"] += 1; m["total"] += b.total; m["tax"] += b.tax; m["tip"] += b.tip
    payments = {
        "paid_bills": len(paid), "void_bills": len(voided), "void_total": money_str(tot(voided, "total")),
        "subtotal": money_str(tot(paid, "subtotal")), "discounts": money_str(tot(paid, "discount_amount")),
        "tax": money_str(tot(paid, "tax")), "service_charge": money_str(tot(paid, "service_charge")),
        "tips": money_str(tot(paid, "tip")), "total": money_str(tot(paid, "total")),
        "by_method": {k: {kk: (money_str(vv) if isinstance(vv, Decimal) else vv) for kk, vv in v.items()} for k, v in by_method.items()},
        "expected_cash": money_str(by_method.get("cash", {}).get("total", Decimal("0.00"))),
    }

    return {
        "date": d.isoformat(),
        "payments": payments,
        "window": {"from": start.isoformat(), "to": end.isoformat()},
        "order_count": len(live), "cancelled_count": len(cancelled),
        "subtotal": money_str(tot(live, "subtotal")), "tax": money_str(tot(live, "tax")),
        "service_charge": money_str(tot(live, "service_charge")), "total": money_str(tot(live, "total")),
        "served_count": len(served), "served_total": money_str(tot(served, "total")),
        "by_status": by_status,
        "top_items": [{"name": name, "quantity": int(qty)} for name, qty in top],
    }
