from decimal import Decimal

from sqlalchemy import func, select

from app.core.config import settings
from app.core.errors import AppException
from app.models.category import Category
from app.models.idempotency_key import IdempotencyKey
from app.models.menu_item import MenuItem
from app.models.order import Order
from app.models.order_item import OrderItem
from app.models.order_status_history import OrderStatusHistory
from app.models.restaurant_settings import RestaurantSettings
from app.models.table import Table
from app.services.audit import audit
from app.utils.enums import ACTIVE_STATUSES, ALLOWED_TRANSITIONS, OrderStatus
from app.utils.money import money


async def _get_settings(db):
    s = await db.get(RestaurantSettings, 1)
    if not s:
        s = RestaurantSettings(id=1, restaurant_name="TableTap")
        db.add(s); await db.flush()
    return s


def _price_calc(items, menu_map, tax_pct: Decimal, sc_pct: Decimal):
    subtotal = Decimal("0.00")
    lines = []
    for i in items:
        m = menu_map[i.menu_item_id]
        line = money(Decimal(m.price) * Decimal(i.quantity))
        subtotal += line
        lines.append((m, i.quantity, i.note, line))
    subtotal = money(subtotal)
    tax = money(subtotal * tax_pct / Decimal("100"))
    sc = money(subtotal * sc_pct / Decimal("100"))
    total = money(subtotal + tax + sc)
    return subtotal, tax, sc, total, lines


async def build_order_preview(db, items_in) -> dict:
    if len(items_in) > 30:
        raise AppException(422, "VALIDATION_ERROR", "Too many lines", {"fields": [{"field": "items", "message": "max 30"}]})
    ids = [i.menu_item_id for i in items_in]
    if len(ids) != len(set(ids)):
        raise AppException(409, "ITEM_UNAVAILABLE", "Duplicate items", {"item_ids": ids})
    # An item is orderable only if the item AND its category are active (a deactivated
    # category used to hide items from /menu while they stayed orderable by id).
    res = await db.execute(
        select(MenuItem, Category.is_active).join(Category, Category.id == MenuItem.category_id)
        .where(MenuItem.id.in_(ids)))
    menu, cat_active = {}, {}
    for m, ca in res.all():
        menu[m.id] = m; cat_active[m.id] = ca
    missing = [i for i in ids if i not in menu]
    bad = [i for i in ids if i in menu and (not menu[i].is_active or not menu[i].is_available or not cat_active[i])]
    if missing or bad:
        raise AppException(409, "ITEM_UNAVAILABLE", "Some items are unavailable", {"item_ids": missing + bad})
    s = await _get_settings(db)
    subtotal, tax, sc, total, lines = _price_calc(items_in, menu, Decimal(s.tax_percent), Decimal(s.service_charge_percent))
    return {"subtotal": str(subtotal), "tax_percent": str(s.tax_percent), "tax": str(tax),
            "service_charge_percent": str(s.service_charge_percent), "service_charge": str(sc),
            "total": str(total), "lines": lines}


async def create_order(db, items_in, table_id, session_id, table_session_id: int, idem_key: str | None = None) -> tuple[Order, bool]:
    """Returns (order, created). `created` is False when an idempotent replay returned
    the existing order. Everything (limits, order, invoice, idempotency key) happens in ONE
    transaction, serialised per table by a row lock so the limit checks cannot race."""
    await db.execute(select(Table.id).where(Table.id == table_id).with_for_update())

    scoped_key = f"{session_id}:{idem_key}" if idem_key else None
    if scoped_key:
        existing = await db.get(IdempotencyKey, scoped_key)
        if existing:
            o = await db.get(Order, existing.order_id)
            if o:
                return o, False

    active = [s.value for s in ACTIVE_STATUSES]
    active_count = (await db.execute(
        select(func.count()).select_from(Order).where(Order.session_id == session_id, Order.status.in_(active))
    )).scalar() or 0
    if active_count >= settings.MAX_ACTIVE_ORDERS_PER_SESSION:
        raise AppException(429, "TOO_MANY_ACTIVE_ORDERS", "Too many active orders for this session")
    table_count = (await db.execute(
        select(func.count()).select_from(Order).where(Order.table_session_id == table_session_id, Order.status.in_(active))
    )).scalar() or 0
    if table_count >= settings.MAX_ACTIVE_ORDERS_PER_TABLE:
        raise AppException(429, "TOO_MANY_ACTIVE_ORDERS", "Too many active orders for this table")

    preview = await build_order_preview(db, items_in)
    order = Order(
        table_id=table_id, table_session_id=table_session_id, session_id=session_id, status=OrderStatus.NEW.value,
        subtotal=Decimal(preview["subtotal"]), tax_percent=Decimal(preview["tax_percent"]),
        tax=Decimal(preview["tax"]), service_charge_percent=Decimal(preview["service_charge_percent"]),
        service_charge=Decimal(preview["service_charge"]), total=Decimal(preview["total"]),
    )
    db.add(order); await db.flush()

    for m, qty, note, line in preview["lines"]:
        db.add(OrderItem(order_id=order.id, menu_item_id=m.id, name_snapshot=m.name,
                         price_snapshot=m.price, quantity=qty, note=note, line_total=line))
    db.add(OrderStatusHistory(order_id=order.id, from_status=None, to_status=OrderStatus.NEW.value))
    if scoped_key:
        db.add(IdempotencyKey(key=scoped_key, order_id=order.id))

    await db.commit()
    await db.refresh(order)
    return order, True


async def transition(db, order: Order, new_status: OrderStatus, staff_id: int) -> Order:
    # Lock the row and re-read the status so two staff members cannot both act on a stale state.
    await db.refresh(order, with_for_update=True)
    current = OrderStatus(order.status)
    if new_status not in ALLOWED_TRANSITIONS[current]:
        await db.rollback()
        raise AppException(409, "INVALID_STATUS_TRANSITION",
                           f"Cannot go from {current.value} to {new_status.value}")
    order.status = new_status.value
    db.add(OrderStatusHistory(order_id=order.id, from_status=current.value,
                              to_status=new_status.value, changed_by_staff_id=staff_id))
    audit(db, staff_id, "order.status", f"order:{order.id}", **{"from": current.value, "to": new_status.value})
    await db.commit()
    await db.refresh(order)
    return order
