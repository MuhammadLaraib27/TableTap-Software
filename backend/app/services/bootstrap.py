from decimal import Decimal

from sqlalchemy import func, select

from app.db.session import SessionLocal
from app.models.billing import PaymentMethod
from app.models.restaurant_settings import RestaurantSettings


async def ensure_default_payment_methods() -> None:
    """First start only: create `cash` (enabled) and `card` (disabled, recorded by staff from the
    card machine). Their tax rate starts at the restaurant's current tax %, and the admin then
    owns it (PATCH /admin/payment-methods/{code})."""
    async with SessionLocal() as db:
        if (await db.execute(select(func.count()).select_from(PaymentMethod))).scalar():
            return
        s = await db.get(RestaurantSettings, 1)
        rate = Decimal(s.tax_percent) if s else Decimal("0.00")
        db.add_all([
            PaymentMethod(code="cash", label="Cash", kind="manual", provider="manual", tax_percent=rate, is_enabled=True, sort_order=1),
            PaymentMethod(code="card", label="Card (POS machine)", kind="manual", provider="manual", tax_percent=rate, is_enabled=False, sort_order=2),
        ])
        await db.commit()
