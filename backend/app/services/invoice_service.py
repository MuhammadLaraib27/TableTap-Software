import secrets
from datetime import datetime, timedelta
from zoneinfo import ZoneInfo

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.models.invoice import Invoice


def business_day(now: datetime | None = None):
    """Business date in the restaurant's timezone (rolls over at BUSINESS_DAY_START_HOUR)."""
    now = now or datetime.now(ZoneInfo(settings.TIMEZONE))
    return (now - timedelta(hours=settings.BUSINESS_DAY_START_HOUR)).date()


async def next_invoice_number(db: AsyncSession) -> str:
    """Atomic: one statement both creates the day's row and increments it, so concurrent
    orders can never read the same counter value (the old read-then-+=1 raced)."""
    day = business_day()
    n = (await db.execute(
        text("INSERT INTO invoice_counters (day, last_number) VALUES (:d, 1) "
             "ON CONFLICT (day) DO UPDATE SET last_number = invoice_counters.last_number + 1 "
             "RETURNING last_number"),
        {"d": day},
    )).scalar_one()
    return f"INV-{day.strftime('%Y%m%d')}-{n:04d}"


async def create_invoice(db: AsyncSession, *, bill_id: int) -> Invoice:
    """Invoices are issued when a bill is PAID (one per table sitting), not when an order is placed."""
    number = await next_invoice_number(db)
    inv = Invoice(bill_id=bill_id, invoice_no=number, share_token=secrets.token_urlsafe(32))
    db.add(inv)
    await db.flush()
    return inv
