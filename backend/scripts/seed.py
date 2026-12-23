"""Demo data (development only). Refuses to run unless DEBUG=true."""
import asyncio
from decimal import Decimal

from sqlalchemy import select

from app.core.config import settings
from app.core.security import hash_password
from app.db.session import SessionLocal, init_db
from app.models.billing import PaymentMethod
from app.models.category import Category
from app.models.menu_item import MenuItem
from app.models.restaurant_settings import RestaurantSettings
from app.models.staff_user import StaffUser
from app.models.table import Table
from app.models.table_session import TableSession


async def main():
    if not settings.DEBUG:
        raise SystemExit("Refusing to seed: this creates admin/admin12345. "
                         "Set DEBUG=true for local development, or use scripts.create_admin in production.")
    await init_db()
    async with SessionLocal() as db:
        if (await db.execute(select(StaffUser).where(StaffUser.username == "admin"))).scalar_one_or_none():
            print("Seed already present; skipping."); return

        # 15% = Sindh restaurant sales tax on cash payments (reduced rate applies to card/wallet/QR).
        # Demo value only: confirm the current rate with SRB / your tax adviser.
        db.add(RestaurantSettings(id=1, restaurant_name="Night Bite",
                                  tax_percent=Decimal("15.00"), service_charge_percent=Decimal("0.00")))
        db.add_all([
            StaffUser(username="admin",   password_hash=hash_password("admin12345"),   role="admin"),
            StaffUser(username="kitchen", password_hash=hash_password("kitchen12345"), role="kitchen"),
            StaffUser(username="waiter",  password_hash=hash_password("waiter12345"),  role="waiter"),
        ])

        # Demo rates only: the admin sets the real ones via PATCH /admin/payment-methods/{code}.
        for code, label, rate, order in (("cash", "Cash", "15.00", 1), ("card", "Card (POS machine)", "8.00", 2)):
            m = await db.get(PaymentMethod, code)
            if not m:
                m = PaymentMethod(code=code, label=label, kind="manual", provider="manual", sort_order=order)
                db.add(m)
            m.tax_percent, m.is_enabled = Decimal(rate), True

        cats = {}
        for i, name in enumerate(["Burgers", "Wraps", "Pizza", "Pasta", "Loaded Fries", "Cool Things"], start=1):
            c = Category(name=name, sort_order=i)
            db.add(c); await db.flush(); cats[name] = c

        items = [
            ("Classic Zinger", "Crispy chicken fillet burger", Decimal("590.00"), "Burgers"),
            ("Double Decker Smash", "Double patty smash burger", Decimal("890.00"), "Burgers"),
            ("Pepperoni Overload", "Loaded pepperoni pizza", Decimal("990.00"), "Pizza"),
            ("Animal Style Loaded Fries", "Fries with cheese and sauce", Decimal("490.00"), "Loaded Fries"),
        ]
        for name, desc, price, cat in items:
            db.add(MenuItem(category_id=cats[cat].id, name=name, description=desc, price=price))

        tables = [Table(table_no=n) for n in (1, 2, 3)]
        db.add_all(tables); await db.flush()
        for t in tables:   # demo convenience: tables start open so a QR scan works right away
            db.add(TableSession(table_id=t.id, status="open"))

        await db.commit()
        print("Seed OK — Night Bite")
        print("Logins: admin/admin12345 | kitchen/kitchen12345 | waiter/waiter12345  (DEVELOPMENT ONLY)")
        print("Tables 1-3. Download QR: GET /api/v1/admin/tables/{n}/qr.png")


if __name__ == "__main__":
    asyncio.run(main())
